"""Tests for the eHYD observation fetcher, with its own history."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers.ehyd.api import (
    EhydConnectionError,
    EhydResponseError,
)
from custom_components.hydro_monitor.providers.ehyd.fetcher import EhydObservationFetcher
from tests import ehyd_fixtures as fixtures

DISCHARGE = HydroMeasurementType.DISCHARGE
GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL
FETCHER = "custom_components.hydro_monitor.providers.ehyd.fetcher"


def _station(station_id: str, measurement_type: HydroMeasurementType) -> HydroStation:
    return HydroStation(
        provider="ehyd",
        station_id=station_id,
        name="Station",
        measurement_types=(measurement_type,),
    )


def _row(value: float, when: datetime, **extra) -> dict:
    """A surface water row of Bangs with another value and time."""
    row = {
        "properties": {
            **fixtures.row(fixtures.surface(), fixtures.BANGS)["properties"],
            "wert": value,
            "zeitpunkt": when.astimezone(UTC).isoformat(),
            **extra,
        }
    }

    return row


def _fetcher(client: MagicMock, mt=DISCHARGE, station_id="200014") -> EhydObservationFetcher:
    return EhydObservationFetcher(client, _station(station_id, mt), mt)


def _client(*rows, diagram=None) -> MagicMock:
    """A client answering with the rows; `diagram` (default: the service has none)."""
    client = MagicMock()
    client.async_get_station = AsyncMock(side_effect=list(rows))
    client.async_get_diagram = AsyncMock(return_value=diagram)

    return client


@pytest.mark.asyncio
async def test_a_new_entry_shows_the_value_and_its_age_at_once() -> None:
    client = _client(fixtures.row(fixtures.surface(), fixtures.BANGS))

    observation = await _fetcher(client).async_update()

    assert observation.value == 82.0
    assert observation.unit == "m³/s"
    assert observation.observed_on == datetime(2026, 12, 10, 19, 35, tzinfo=UTC)
    assert observation.sample_count == 1
    assert observation.change_1d is None  # no history yet
    client.async_get_station.assert_awaited_once_with(
        "i000501:pegel_aktuell", "200014"
    )


@pytest.mark.asyncio
async def test_groundwater_is_asked_from_its_own_collection() -> None:
    client = _client(fixtures.row(fixtures.groundwater(), fixtures.ACHAU))

    observation = await _fetcher(client, GROUNDWATER, "300012").async_update()

    assert observation.value == 171.16 and observation.unit == "m ü.A"
    client.async_get_station.assert_awaited_once_with(
        "i000501:grundwasser_aktuell", "300012"
    )


@pytest.mark.asyncio
async def test_the_same_reading_is_not_counted_twice() -> None:
    row = fixtures.row(fixtures.surface(), fixtures.BANGS)
    fetcher = _fetcher(_client(row, row, row))

    for _ in range(3):
        observation = await fetcher.async_update()

    assert observation.sample_count == 1


@pytest.mark.asyncio
async def test_the_history_grows_and_the_trends_appear() -> None:
    """Test three days of half-hourly readings: 1-day trend yes, 7-day not yet."""
    start = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    steps = 3 * 48
    rows = [_row(100.0 + i * 0.5, start + timedelta(minutes=30 * i)) for i in range(steps)]
    fetcher = _fetcher(_client(*rows))

    first = await fetcher.async_update()
    for _ in range(steps - 2):
        await fetcher.async_update()
    last = await fetcher.async_update()

    assert first.change_1d is None
    assert last.sample_count == steps
    assert last.change_1d == pytest.approx(24.0)  # 0.5 per half hour, 24 per day
    assert last.change_7d is None
    assert last.maximum_30d == 100.0 + (steps - 1) * 0.5
    assert last.minimum_30d == 100.0


@pytest.mark.asyncio
async def test_a_station_without_a_value_keeps_its_last_reading() -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    silent = _row(None, now + timedelta(hours=1))
    silent["properties"]["zeitpunkt"] = None
    fetcher = _fetcher(_client(_row(5.0, now), silent))

    await fetcher.async_update()
    observation = await fetcher.async_update()

    assert observation.value == 5.0
    assert observation.observed_on == now  # the age sensor shows how old it is


@pytest.mark.asyncio
async def test_a_station_that_never_had_a_value_has_none() -> None:
    row = next(r for r in fixtures.surface() if r["properties"]["wert"] is None)

    observation = await _fetcher(_client(row)).async_update()

    assert observation.value is None and observation.sample_count == 0


@pytest.mark.asyncio
async def test_a_stale_groundwater_station_is_marked() -> None:
    row = next(r for r in fixtures.groundwater() if r["properties"]["transp"])

    observation = await _fetcher(_client(row), GROUNDWATER, "x1").async_update()

    assert observation.quality_flag == "stale"
    assert observation.value is not None


@pytest.mark.asyncio
async def test_a_station_gone_from_the_service_is_an_error() -> None:
    with pytest.raises(EhydResponseError, match="no longer in the service"):
        await _fetcher(_client(None)).async_update()


@pytest.mark.asyncio
async def test_a_failed_request_is_an_error_for_the_coordinator() -> None:
    client = MagicMock()
    client.async_get_station = AsyncMock(side_effect=EhydConnectionError("down"))

    with pytest.raises(EhydConnectionError):
        await _fetcher(client).async_update()


@pytest.mark.asyncio
async def test_a_hanging_service_ends_at_the_budget() -> None:
    async def hang(*_args: object) -> dict:
        await asyncio.sleep(10)
        return {}

    client = MagicMock()
    client.async_get_station = hang

    with (
        patch(f"{FETCHER}.UPDATE_BUDGET_SECONDS", 0.01),
        pytest.raises(EhydConnectionError, match="did not answer"),
    ):
        await _fetcher(client).async_update()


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
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    station = _station("200014", DISCHARGE)

    before = EhydObservationFetcher(
        _client(_row(5.0, now), _row(6.0, now + timedelta(minutes=30))),
        station,
        DISCHARGE,
        MagicMock(),
    )
    await before.async_update()
    await before.async_update()

    after = EhydObservationFetcher(
        _client(_row(7.0, now + timedelta(hours=1))), station, DISCHARGE, MagicMock()
    )
    observation = await after.async_update()  # a new instance, as after a restart

    assert observation.sample_count == 3
    assert observation.minimum_30d == 5.0
    assert _Store.keys[0] == "hydro_monitor.ehyd_history_200014_discharge"
