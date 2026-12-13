"""Tests for the Rijkswaterstaat observation fetcher: seeding, gaps, datums, tide."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers.rws.api import RwsConnectionError
from custom_components.hydro_monitor.providers.rws.fetcher import RwsObservationFetcher
from tests import rws_fixtures as fixtures

LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
FETCHER = "custom_components.hydro_monitor.providers.rws.fetcher"


def _station(code: str, datum: str | None = None) -> HydroStation:
    return HydroStation(
        provider="rws",
        station_id=code,
        name="Station",
        measurement_types=(LEVEL,),
        elevation_system=datum,
    )


def _group(points: list[tuple[datetime, float]], datum: str = "NAP", quantity: str = "WATHTE") -> dict:
    return {
        "Locatie": {"Code": "x"},
        "AquoMetadata": {"Grootheid": {"Code": quantity}, "Hoedanigheid": {"Code": datum}},
        "MetingenLijst": [
            {
                "Tijdstip": when.isoformat(),
                "Meetwaarde": {"Waarde_Numeriek": value},
                "WaarnemingMetadata": {"Kwaliteitswaardecode": "00"},
            }
            for when, value in points
        ],
    }


def _ten_minutes(end: datetime, count: int, value=lambda i: 500.0 + i) -> list[tuple[datetime, float]]:
    return [(end - timedelta(minutes=10 * (count - 1 - i)), value(i)) for i in range(count)]


def _client(*answers: list[dict]) -> MagicMock:
    client = MagicMock()
    client.async_get_series = AsyncMock(side_effect=list(answers))

    return client


def _recent(minutes: int = 5) -> datetime:
    return datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(minutes=minutes)


@pytest.mark.asyncio
async def test_a_new_entry_asks_for_31_days_and_has_its_trends_at_once() -> None:
    end = _recent()
    points = _ten_minutes(end, 31 * 144, lambda i: 400.0 + i * 0.05)
    client = _client([_group(points)])
    fetcher = RwsObservationFetcher(client, _station("x", "NAP"), LEVEL)

    observation = await fetcher.async_update()

    start, asked_end = client.async_get_series.await_args.args[2:4]
    assert asked_end - start >= timedelta(days=30, hours=23)
    assert observation.value == points[-1][1]
    assert observation.change_1h is not None
    assert observation.change_1d is not None
    assert observation.change_7d is not None
    # The extremes cover the last 30 of the 31 days.
    assert 405 < observation.minimum_30d < 410
    assert observation.maximum_30d == points[-1][1]
    # Thinned: the last three hours stay at 10 minutes, the rest at half hours.
    assert 1400 < observation.sample_count < 1600


@pytest.mark.asyncio
async def test_a_later_update_asks_only_for_the_last_hours() -> None:
    end = _recent(30)
    client = _client(
        [_group(_ten_minutes(end, 300))],
        [_group(_ten_minutes(end + timedelta(minutes=10), 19))],
    )
    fetcher = RwsObservationFetcher(client, _station("x", "NAP"), LEVEL)

    await fetcher.async_update()
    await fetcher.async_update()

    first, second = client.async_get_series.await_args_list
    window = second.args[3] - second.args[2]
    assert window <= timedelta(hours=3, minutes=1)
    assert first.args[3] - first.args[2] >= timedelta(days=30)


@pytest.mark.asyncio
async def test_after_a_gap_the_gap_is_asked() -> None:
    old_end = _recent() - timedelta(days=4)
    client = _client(
        [_group(_ten_minutes(old_end, 300))],
        [_group(_ten_minutes(_recent(), 4 * 144))],
    )
    fetcher = RwsObservationFetcher(client, _station("x", "NAP"), LEVEL)

    await fetcher.async_update()
    await fetcher.async_update()

    second = client.async_get_series.await_args_list[1]
    assert timedelta(days=3) < second.args[3] - second.args[2] < timedelta(days=5)


@pytest.mark.asyncio
async def test_the_same_readings_are_not_counted_twice() -> None:
    end = _recent()
    points = _ten_minutes(end, 50)
    client = _client([_group(points)], [_group(points)])
    fetcher = RwsObservationFetcher(client, _station("x", "NAP"), LEVEL)

    first = await fetcher.async_update()
    second = await fetcher.async_update()

    assert first.sample_count == second.sample_count


@pytest.mark.asyncio
async def test_a_series_without_content_keeps_the_history() -> None:
    end = _recent(60)
    client = _client([_group(_ten_minutes(end, 100))], [])
    fetcher = RwsObservationFetcher(client, _station("x", "NAP"), LEVEL)

    first = await fetcher.async_update()
    second = await fetcher.async_update()

    assert second.value == first.value
    assert second.observed_on == first.observed_on


@pytest.mark.asyncio
async def test_a_location_that_never_had_a_value_has_none() -> None:
    fetcher = RwsObservationFetcher(_client([]), _station("x", "NAP"), LEVEL)

    observation = await fetcher.async_update()

    assert observation.value is None
    assert observation.unit == "cm"
    assert observation.sample_count == 0


@pytest.mark.asyncio
async def test_a_level_keeps_the_datum_it_started_with() -> None:
    """Test Maastricht: a station set up on TAW is never fed from the NAP group."""
    end = _recent()
    nap = _group(_ten_minutes(end, 20, lambda i: 3900.0 + i), "NAP")
    taw = _group(_ten_minutes(end - timedelta(minutes=20), 20, lambda i: 4100.0 + i), "TAW")
    fetcher = RwsObservationFetcher(_client([nap, taw]), _station("x", "TAW"), LEVEL)

    observation = await fetcher.async_update()

    assert 4100 <= observation.value < 4200


@pytest.mark.asyncio
async def test_an_entry_without_a_datum_pins_the_first_it_sees() -> None:
    end = _recent()
    client = _client(
        [_group(_ten_minutes(end, 20, lambda i: 3900.0 + i), "NAP")],
        [
            _group(_ten_minutes(end + timedelta(minutes=10), 5, lambda i: 3920.0 + i), "NAP"),
            _group(_ten_minutes(end + timedelta(minutes=30), 5, lambda i: 4150.0 + i), "TAW"),
        ],
    )
    fetcher = RwsObservationFetcher(client, _station("x"), LEVEL)

    await fetcher.async_update()
    observation = await fetcher.async_update()

    assert observation.value < 4000  # never the TAW figures


@pytest.mark.asyncio
async def test_a_discharge_has_no_datum() -> None:
    end = _recent()
    group = _group(_ten_minutes(end, 10), datum="NVT", quantity="Q")
    station = HydroStation(
        provider="rws", station_id="x", name="x", measurement_types=(DISCHARGE,)
    )

    observation = await RwsObservationFetcher(_client([group]), station, DISCHARGE).async_update()

    assert observation.unit == "m³/s"
    assert observation.value is not None


@pytest.mark.asyncio
async def test_a_tidal_gauge_has_no_trends(monkeypatch) -> None:
    from custom_components.hydro_monitor.providers.rws import mapper

    group = fixtures.series(fixtures.YERSEKE, "water_level")["WaarnemingenLijst"][0]
    points = mapper.points_of(group, LEVEL)
    shift = datetime.now(UTC) - points[-1][0] - timedelta(minutes=5)
    shifted = _group([(when + shift, value) for when, value in points])
    fetcher = RwsObservationFetcher(_client([shifted]), _station("yerseke", "NAP"), LEVEL)

    observation = await fetcher.async_update()

    assert observation.quality_flag == "tidal"
    assert observation.change_1h is None and observation.change_1d is None
    assert observation.maximum_30d is not None


@pytest.mark.asyncio
async def test_a_failed_request_is_an_error_for_the_coordinator() -> None:
    client = MagicMock()
    client.async_get_series = AsyncMock(side_effect=RwsConnectionError("down"))

    with pytest.raises(RwsConnectionError):
        await RwsObservationFetcher(client, _station("x"), LEVEL).async_update()


@pytest.mark.asyncio
async def test_a_hanging_service_ends_at_the_budget() -> None:
    async def hang(*_args: object) -> list:
        await asyncio.sleep(10)
        return []

    client = MagicMock()
    client.async_get_series = hang

    with (
        patch(f"{FETCHER}.UPDATE_BUDGET_SECONDS", 0.01),
        pytest.raises(RwsConnectionError, match="did not answer"),
    ):
        await RwsObservationFetcher(client, _station("x"), LEVEL).async_update()


class _Store:
    """Home Assistant's Store with its data in memory."""

    data = None
    keys: list[str] = []

    def __init__(self, hass, version, key) -> None:
        _Store.keys.append(key)

    async def async_load(self):
        return _Store.data

    def async_delay_save(self, producer, delay) -> None:
        _Store.data = producer()


@pytest.mark.asyncio
async def test_the_history_is_kept_in_storage_across_a_restart(monkeypatch) -> None:
    monkeypatch.setattr(f"{FETCHER}.Store", _Store)
    _Store.data, _Store.keys = None, []
    end = _recent(40)
    station = _station("lobith", "NAP")

    before = RwsObservationFetcher(
        _client([_group(_ten_minutes(end, 600))]), station, LEVEL, MagicMock()
    )
    await before.async_update()

    client = _client([_group(_ten_minutes(end + timedelta(minutes=30), 4))])
    after = RwsObservationFetcher(client, station, LEVEL, MagicMock())
    observation = await after.async_update()  # a new instance, as after a restart

    asked = client.async_get_series.await_args
    assert asked.args[3] - asked.args[2] < timedelta(days=1)  # not the 31 days again
    assert observation.sample_count > 150  # 100 hours thinned to half hours
    assert _Store.keys[0] == "hydro_monitor.rws_history_lobith_water_level"
