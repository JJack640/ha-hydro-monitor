"""Tests for the Hub'Eau observation fetcher."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers.hubeau.api import (
    HubeauConnectionError,
)
from custom_components.hydro_monitor.providers.hubeau.fetcher import (
    HubeauObservationFetcher,
)
from tests import hubeau_fixtures as fixtures

WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
MONOTONIC = "custom_components.hydro_monitor.providers.hubeau.fetcher.time.monotonic"
SIX_HOURS = 6 * 3600


def _station() -> HydroStation:
    return HydroStation(
        provider="hubeau",
        station_id=fixtures.KEHL,
        name="Le Rhin en Allemagne [Kehl-Kronenhof]",
        measurement_types=(WATER_LEVEL, DISCHARGE),
    )


def _client(grandeur: str = "H") -> MagicMock:
    """A client answering with the real captures of the Rhine at Kehl."""
    client = MagicMock()
    client.async_get_recent = AsyncMock(
        return_value=[fixtures.latest(fixtures.KEHL, grandeur)]
    )
    client.async_get_history = AsyncMock(
        return_value=fixtures.history(fixtures.KEHL, grandeur)
    )
    # Vigicrues, the fallback: down unless a test says otherwise.
    client.async_get_vigicrues_recent = AsyncMock(
        side_effect=HubeauConnectionError("vigicrues down")
    )
    return client


def _fetcher(
    client: MagicMock, measurement_type: HydroMeasurementType = WATER_LEVEL
) -> HubeauObservationFetcher:
    return HubeauObservationFetcher(client, _station(), measurement_type)


@pytest.mark.asyncio
async def test_water_level_update() -> None:
    """Test a full update of the real Rhine station."""
    client = _client("H")

    observation = await _fetcher(client).async_update()

    latest = fixtures.latest(fixtures.KEHL, "H")
    assert observation.measurement_type is WATER_LEVEL
    assert observation.value == latest["resultat_obs"] / 10
    assert observation.unit == "cm"
    assert observation.quality_flag == "Non qualifiée"
    assert observation.change_7d is not None
    client.async_get_recent.assert_awaited_once_with(fixtures.KEHL, "H")
    client.async_get_history.assert_awaited_once_with(fixtures.KEHL, "H")


@pytest.mark.asyncio
async def test_discharge_update_asks_for_q() -> None:
    """Test discharge: Q, converted to m³/s, flagged "Douteuse"."""
    client = _client("Q")

    observation = await _fetcher(client, DISCHARGE).async_update()

    client.async_get_recent.assert_awaited_once_with(fixtures.KEHL, "Q")
    assert observation.unit == "m³/s"
    assert observation.value == fixtures.latest(fixtures.KEHL, "Q")["resultat_obs"] / 1000
    assert observation.quality_flag == "Douteuse"


@pytest.mark.asyncio
async def test_history_is_kept_between_updates() -> None:
    """Test the big request is not repeated every half hour."""
    client = _client()
    fetcher = _fetcher(client)

    with patch(MONOTONIC, return_value=1000.0):
        await fetcher.async_update()
    with patch(MONOTONIC, return_value=1000.0 + SIX_HOURS - 60):
        await fetcher.async_update()

    assert client.async_get_recent.await_count == 2
    client.async_get_history.assert_awaited_once()


@pytest.mark.asyncio
async def test_history_is_refreshed_after_six_hours() -> None:
    """Test the history is fetched again once it is old."""
    client = _client()
    fetcher = _fetcher(client)

    with patch(MONOTONIC, return_value=1000.0):
        await fetcher.async_update()
    with patch(MONOTONIC, return_value=1000.0 + SIX_HOURS + 1):
        await fetcher.async_update()

    assert client.async_get_history.await_count == 2


@pytest.mark.asyncio
async def test_failing_history_refresh_keeps_the_last_history(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test a hang on the big request does not take the reading down."""
    client = _client()
    fetcher = _fetcher(client)

    with patch(MONOTONIC, return_value=1000.0):
        first = await fetcher.async_update()
    client.async_get_history.side_effect = HubeauConnectionError("hang")
    with patch(MONOTONIC, return_value=1000.0 + SIX_HOURS + 1):
        second = await fetcher.async_update()

    assert second.change_7d == first.change_7d
    assert second.sample_count == first.sample_count
    assert "Could not refresh the Hub'Eau history" in caplog.text


@pytest.mark.asyncio
async def test_failing_history_is_retried_on_the_next_update() -> None:
    """Test a failed refresh does not postpone the next try by six hours."""
    client = _client()
    client.async_get_history.side_effect = [
        HubeauConnectionError("hang"),
        fixtures.history(fixtures.KEHL, "H"),
    ]
    fetcher = _fetcher(client)

    with patch(MONOTONIC, return_value=1000.0):
        await fetcher.async_update()
    with patch(MONOTONIC, return_value=1000.0 + 1800):
        observation = await fetcher.async_update()

    assert client.async_get_history.await_count == 2
    assert observation.change_7d is not None


@pytest.mark.asyncio
async def test_value_without_a_history() -> None:
    """Test the first history failing still gives the value, without trends."""
    client = _client()
    client.async_get_history.side_effect = HubeauConnectionError("hang")

    observation = await _fetcher(client).async_update()

    assert observation.value == fixtures.latest(fixtures.KEHL, "H")["resultat_obs"] / 10
    assert observation.change_1d is None
    assert observation.change_7d is None
    assert observation.sample_count == 1


@pytest.mark.asyncio
async def test_failure_of_the_newest_observation_fails_the_update() -> None:
    """Test no newest observation, no reading: the coordinator reports it."""
    client = _client()
    client.async_get_recent.side_effect = HubeauConnectionError("down")

    with pytest.raises(HubeauConnectionError):
        await _fetcher(client).async_update()


@pytest.mark.asyncio
async def test_a_silent_station_gives_the_history_value() -> None:
    """Test no recent observation falls back to the last hourly point."""
    client = _client()
    client.async_get_recent.return_value = []

    observation = await _fetcher(client).async_update()

    history = fixtures.history(fixtures.KEHL, "H")
    newest = max(history, key=lambda row: row["date_obs"])
    assert observation.value == newest["resultat_obs"] / 10
    assert observation.quality_flag is None


@pytest.mark.asyncio
async def test_a_station_without_any_data() -> None:
    """Test nothing at all: no value, the unit known."""
    client = _client()
    client.async_get_recent.return_value = []
    client.async_get_history.return_value = []

    observation = await _fetcher(client).async_update()

    assert observation.value is None
    assert observation.unit == "cm"


# --- update budget ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_hanging_primary_request_ends_at_the_budget() -> None:
    """Test the first update cannot hold up the start of Home Assistant."""
    import asyncio

    async def hang(*_args: object) -> dict:
        await asyncio.sleep(10)
        return {}

    client = _client()
    client.async_get_recent = hang

    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.fetcher."
            "PRIMARY_BUDGET_SECONDS",
            0.01,
        ),
        pytest.raises(HubeauConnectionError, match="did not answer"),
    ):
        await _fetcher(client).async_update()


@pytest.mark.asyncio
async def test_a_hanging_history_does_not_take_the_value_down() -> None:
    """Test the optional history has its own, shorter budget and is tolerated."""
    import asyncio

    async def hang(*_args: object) -> list:
        await asyncio.sleep(10)
        return []

    client = _client()
    client.async_get_history = hang

    with patch(
        "custom_components.hydro_monitor.providers.hubeau.fetcher."
        "HISTORY_BUDGET_SECONDS",
        0.01,
    ):
        observation = await _fetcher(client).async_update()

    assert observation.value is not None


# --- Vigicrues fallback ------------------------------------------------------------


def _vigicrues_rows(newest: str = "2026-11-22T10:20:00Z", count: int = 12):
    """Rows as the client returns them: newest first, mm, 10-minute steps."""
    from datetime import datetime, timedelta

    end = datetime.fromisoformat(newest.replace("Z", "+00:00"))

    return [
        {
            "date_obs": (end - timedelta(minutes=10 * index)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "resultat_obs": 2100.0 - 5.0 * index,
            "libelle_qualification_obs": None,
        }
        for index in range(count)
    ]


@pytest.mark.asyncio
async def test_vigicrues_takes_over_when_hubeau_does_not_answer(caplog) -> None:
    """Test the entry keeps its value (marked) while Hub'Eau is down."""
    client = _client()
    client.async_get_recent.side_effect = HubeauConnectionError("503")
    client.async_get_vigicrues_recent = AsyncMock(return_value=_vigicrues_rows())

    observation = await _fetcher(client).async_update()

    assert observation.value == 210.0  # 2100 mm
    assert observation.quality_flag == "Vigicrues (fallback, Hub'Eau unavailable)"
    client.async_get_vigicrues_recent.assert_awaited_once_with(fixtures.KEHL, "H")
    # Hub'Eau is not asked for its history while it is down; the cached one stays.
    client.async_get_history.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_fallback_is_logged_when_it_starts_and_when_it_ends(caplog) -> None:
    """Test one warning going in, one info coming out, nothing in between."""
    import logging

    client = _client()
    fetcher = _fetcher(client)
    client.async_get_vigicrues_recent = AsyncMock(return_value=_vigicrues_rows())

    with caplog.at_level(logging.INFO):
        client.async_get_recent.side_effect = HubeauConnectionError("503")
        await fetcher.async_update()
        await fetcher.async_update()
        client.async_get_recent.side_effect = None
        client.async_get_recent.return_value = [fixtures.latest(fixtures.KEHL, "H")]
        observation = await fetcher.async_update()

    messages = [r.getMessage() for r in caplog.records if "Hub'Eau" in r.getMessage()]
    assert sum("taking the measurements from Vigicrues" in m for m in messages) == 1
    assert sum("answers again" in m for m in messages) == 1
    assert observation.quality_flag != "Vigicrues (fallback, Hub'Eau unavailable)"


@pytest.mark.asyncio
async def test_when_both_sources_fail_the_error_names_both() -> None:
    client = _client()
    client.async_get_recent.side_effect = HubeauConnectionError("HTTP 503")

    with pytest.raises(HubeauConnectionError) as error:
        await _fetcher(client).async_update()

    assert "HTTP 503" in str(error.value)
    assert "Vigicrues fallback failed too" in str(error.value)


@pytest.mark.asyncio
async def test_a_vigicrues_answer_without_recent_rows_is_not_a_value() -> None:
    client = _client()
    client.async_get_recent.side_effect = HubeauConnectionError("HTTP 503")
    client.async_get_vigicrues_recent = AsyncMock(return_value=[])

    with pytest.raises(HubeauConnectionError, match="no recent data"):
        await _fetcher(client).async_update()


@pytest.mark.asyncio
async def test_a_hanging_hubeau_falls_back_within_the_budget() -> None:
    """Test a hang (not an error) also ends in the fallback."""
    import asyncio

    async def hang(*_args: object) -> list:
        await asyncio.sleep(10)
        return []

    client = _client()
    client.async_get_recent = hang
    client.async_get_vigicrues_recent = AsyncMock(return_value=_vigicrues_rows())

    with patch(
        "custom_components.hydro_monitor.providers.hubeau.fetcher."
        "PRIMARY_BUDGET_SECONDS",
        0.01,
    ):
        observation = await _fetcher(client).async_update()

    assert observation.quality_flag == "Vigicrues (fallback, Hub'Eau unavailable)"


# --- the station's own history ----------------------------------------------------------

import asyncio  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from custom_components.hydro_monitor.providers.hubeau import fetcher as fetcher_module  # noqa: E402
from custom_components.hydro_monitor.providers.reference import to_dict  # noqa: E402

FETCHER = "custom_components.hydro_monitor.providers.hubeau.fetcher"
STRASBOURG_STATION = HydroStation(
    provider="hubeau",
    station_id=fixtures.STRASBOURG,
    name="Le Rhin à Strasbourg",
    measurement_types=(WATER_LEVEL, DISCHARGE),
)


class _FakeHass:
    """Runs background tasks like Home Assistant does, and remembers them."""

    def __init__(self) -> None:
        self.tasks: list[asyncio.Task] = []

    def async_create_background_task(self, coroutine, name, eager_start=True):
        task = asyncio.ensure_future(coroutine)
        self.tasks.append(task)

        return task

    async def finish(self) -> None:
        await asyncio.gather(*self.tasks)


class _FakeStore:
    """Home Assistant's Store with its data in memory."""

    instances: list["_FakeStore"] = []

    def __init__(self, hass, version, key) -> None:
        self.key = key
        self.data = None
        self.saved: list[dict] = []
        _FakeStore.instances.append(self)

    async def async_load(self):
        return self.data

    async def async_save(self, data) -> None:
        self.data = data
        self.saved.append(data)


@pytest.fixture
def store(monkeypatch):
    _FakeStore.instances = []
    monkeypatch.setattr(f"{FETCHER}.Store", _FakeStore)

    return _FakeStore


def _history_client(mt: HydroMeasurementType = WATER_LEVEL) -> MagicMock:
    """A client of the Rhine at Strasbourg with its real daily history."""
    grandeur = "H" if mt is WATER_LEVEL else "Q"
    client = MagicMock()
    client.async_get_recent = AsyncMock(return_value=fixtures.recent("H"))
    client.async_get_history = AsyncMock(return_value=[])
    client.async_get_vigicrues_recent = AsyncMock(
        side_effect=HubeauConnectionError("vigicrues down")
    )
    client.async_get_daily_series = AsyncMock(
        side_effect=lambda code, quantity: fixtures.obs_elab(quantity)
    )
    assert grandeur
    return client


def _strasbourg(client, mt=WATER_LEVEL, hass=None) -> HubeauObservationFetcher:
    return HubeauObservationFetcher(client, STRASBOURG_STATION, mt, hass)


@pytest.mark.asyncio
async def test_without_home_assistant_there_is_no_history_and_no_task() -> None:
    client = _history_client()

    observation = await _strasbourg(client).async_update()

    assert observation.reference is None and observation.reference_error is None
    client.async_get_daily_series.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_history_never_holds_up_an_update(store) -> None:
    """Test the first update returns at once and the download runs in the background."""
    hass = _FakeHass()
    client = _history_client()
    fetcher = _strasbourg(client, hass=hass)
    ready = MagicMock()
    fetcher.on_data_ready = ready

    first = await fetcher.async_update()

    assert first.reference is None and first.reference_error is None  # still calculating
    assert len(hass.tasks) == 1
    ready.assert_not_called()

    await hass.finish()

    ready.assert_called_once()
    second = await fetcher.async_update()
    assert second.reference is not None
    assert second.reference.quantity == "HIXnJ" and second.reference.days == 5016
    assert second.reference_error is None
    client.async_get_daily_series.assert_awaited_once_with(fixtures.STRASBOURG, "HIXnJ")
    assert len(hass.tasks) == 1  # fresh: not downloaded again


@pytest.mark.asyncio
async def test_the_history_is_kept_in_storage(store) -> None:
    hass = _FakeHass()
    fetcher = _strasbourg(_history_client(), hass=hass)

    await fetcher.async_update()
    await hass.finish()

    (instance,) = store.instances
    assert instance.key == f"hydro_monitor.hubeau_reference_{fixtures.STRASBOURG}_water_level"
    (saved,) = instance.saved
    assert saved["reference"]["days"] == 5016
    assert saved["error"] is None
    assert datetime.fromisoformat(saved["fetched_at"]).tzinfo is not None


@pytest.mark.asyncio
async def test_a_stored_history_is_used_without_downloading(store) -> None:
    """Test a restart finds the history on disk: values at once, no request."""
    hass = _FakeHass()
    first = _strasbourg(_history_client(), hass=hass)
    await first.async_update()
    await hass.finish()
    kept = store.instances[0].data

    hass2 = _FakeHass()
    client2 = _history_client()
    second = _strasbourg(client2, hass=hass2)
    store.instances[-1].data = kept  # the second fetcher's store reads the same file
    observation = await second.async_update()

    assert observation.reference is not None  # on the very first update
    assert hass2.tasks == []
    client2.async_get_daily_series.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_month_old_history_is_calculated_again_but_stays_meanwhile(store) -> None:
    hass = _FakeHass()
    fetcher = _strasbourg(_history_client(), hass=hass)
    await fetcher.async_update()
    await hass.finish()
    fetcher._reference_fetched_at = datetime.now(UTC) - timedelta(days=31)

    observation = await fetcher.async_update()

    assert observation.reference is not None  # the old one is shown during the refresh
    assert len(hass.tasks) == 2


@pytest.mark.asyncio
async def test_only_one_download_runs_at_a_time(store) -> None:
    hass = _FakeHass()
    fetcher = _strasbourg(_history_client(), hass=hass)

    await fetcher.async_update()
    await fetcher.async_update()
    await fetcher.async_update()

    assert len(hass.tasks) == 1
    await hass.finish()


@pytest.mark.asyncio
async def test_a_failed_download_is_explained_and_retried_later(store, monkeypatch) -> None:
    hass = _FakeHass()
    client = _history_client()
    client.async_get_daily_series = AsyncMock(side_effect=HubeauConnectionError("HTTP 503"))
    fetcher = _strasbourg(client, hass=hass)
    clock = [1000.0]
    monkeypatch.setattr(f"{FETCHER}.time.monotonic", lambda: clock[0])

    await fetcher.async_update()
    await hass.finish()
    observation = await fetcher.async_update()

    assert observation.reference is None
    assert "could not be downloaded yet" in observation.reference_error
    assert "HTTP 503" in observation.reference_error
    assert store.instances[0].saved == []  # a failed request is not a result
    assert len(hass.tasks) == 1  # not again within the pause

    clock[0] += 6 * 3600 + 1
    client.async_get_daily_series = AsyncMock(
        side_effect=lambda code, quantity: fixtures.obs_elab(quantity)
    )
    await fetcher.async_update()
    await hass.finish()

    assert len(hass.tasks) == 2
    assert (await fetcher.async_update()).reference is not None


@pytest.mark.asyncio
async def test_a_failed_download_keeps_the_history_that_was_there(store) -> None:
    hass = _FakeHass()
    client = _history_client()
    fetcher = _strasbourg(client, hass=hass)
    await fetcher.async_update()
    await hass.finish()
    fetcher._reference_fetched_at = datetime.now(UTC) - timedelta(days=31)
    client.async_get_daily_series = AsyncMock(side_effect=HubeauConnectionError("down"))

    await fetcher.async_update()
    await hass.finish()
    observation = await fetcher.async_update()

    assert observation.reference is not None
    assert observation.reference_error is None


@pytest.mark.asyncio
async def test_a_station_without_a_usable_history_is_remembered_as_such(store) -> None:
    """Test Strasbourg's doubtful discharge: explained, and not downloaded every day."""
    hass = _FakeHass()
    client = _history_client(DISCHARGE)
    fetcher = _strasbourg(client, DISCHARGE, hass)

    await fetcher.async_update()
    await hass.finish()
    observation = await fetcher.async_update()

    assert observation.reference is None
    assert "QIXnJ" in observation.reference_error and "QmnJ" in observation.reference_error
    # Peaks first, then the daily mean.
    assert [c.args[1] for c in client.async_get_daily_series.await_args_list] == [
        "QIXnJ",
        "QmnJ",
    ]
    (saved,) = store.instances[0].saved
    assert saved["reference"] is None and saved["error"] == observation.reference_error
    assert len(hass.tasks) == 1  # known: no new download for a month


@pytest.mark.asyncio
async def test_the_mean_is_used_when_too_few_peaks_are_usable(store) -> None:
    """Test QIXnJ without usable days falls back to QmnJ."""
    hass = _FakeHass()
    client = _history_client(DISCHARGE)

    def series(code: str, quantity: str) -> list[dict]:
        if quantity == "QIXnJ":
            return []

        return [
            {
                "date_obs_elab": (datetime(2000, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d"),
                "resultat_obs_elab": 2000.0 + i,
                "code_statut": 16,
                "code_qualification": 20,
            }
            for i in range(1300)
        ]

    client.async_get_daily_series = AsyncMock(side_effect=series)
    fetcher = _strasbourg(client, DISCHARGE, hass)

    await fetcher.async_update()
    await hass.finish()
    observation = await fetcher.async_update()

    assert observation.reference.quantity == "QmnJ"
    assert observation.reference.unit == "m³/s"


@pytest.mark.asyncio
async def test_no_history_download_while_hubeau_is_down(store) -> None:
    hass = _FakeHass()
    client = _history_client()
    client.async_get_recent.side_effect = HubeauConnectionError("503")
    client.async_get_vigicrues_recent = AsyncMock(
        return_value=[
            {
                "date_obs": "2026-11-29T20:00:00Z",
                "resultat_obs": 1180.0,
                "libelle_qualification_obs": None,
            }
        ]
    )

    await _strasbourg(client, hass=hass).async_update()

    assert hass.tasks == []
    client.async_get_daily_series.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_background_download_stops_with_the_entry(store) -> None:
    hass = _FakeHass()
    client = _history_client()
    started = asyncio.Event()

    async def slow(code: str, quantity: str) -> list:
        started.set()
        await asyncio.sleep(30)
        return []

    client.async_get_daily_series = slow
    fetcher = _strasbourg(client, hass=hass)
    await fetcher.async_update()
    await started.wait()

    await fetcher.async_shutdown()

    assert hass.tasks[0].cancelled()
    await fetcher.async_shutdown()  # harmless when nothing runs


@pytest.mark.asyncio
async def test_a_corrupt_stored_history_is_ignored(store) -> None:
    hass = _FakeHass()
    fetcher = _strasbourg(_history_client(), hass=hass)
    store.instances[-1].data = {"fetched_at": "x", "reference": {"nonsense": 1}, "error": 5}

    observation = await fetcher.async_update()

    assert observation.reference is None and observation.reference_error is None
    assert len(hass.tasks) == 1  # recalculated


@pytest.mark.asyncio
async def test_groundwater_and_unknown_types_have_no_history_quantities(store) -> None:
    from custom_components.hydro_monitor.providers.hubeau.const import REFERENCE_QUANTITIES

    assert set(REFERENCE_QUANTITIES) == {WATER_LEVEL, DISCHARGE}
    assert REFERENCE_QUANTITIES[WATER_LEVEL] == ("HIXnJ",)
    assert REFERENCE_QUANTITIES[DISCHARGE] == ("QIXnJ", "QmnJ")
    assert to_dict  # imported for the storage round trip above
    assert fetcher_module


@pytest.mark.asyncio
async def test_the_recent_rows_give_the_value_and_the_hourly_trend(monkeypatch) -> None:
    """Test the real last hours of the Rhine at Strasbourg."""
    client = _history_client()
    newest_row = fixtures.recent("H")[0]["date_obs"]
    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now",
        lambda: datetime.fromisoformat(newest_row.replace("Z", "+00:00")),
    )

    observation = await _strasbourg(client).async_update()

    newest = fixtures.recent("H")[0]
    assert observation.value == newest["resultat_obs"] / 10
    assert observation.change_1h is not None
    assert abs(observation.change_1h) < 10  # cm per hour: a quiet river


@pytest.mark.asyncio
async def test_a_silent_station_has_a_value_but_no_hourly_trend() -> None:
    """Test Strasbourg's discharge (silent for days): the old value, no "last hour"."""
    client = _history_client(DISCHARGE)
    client.async_get_recent = AsyncMock(
        return_value=[
            {
                "date_obs": "2026-11-24T12:50:00Z",
                "resultat_obs": 1410000.0,
                "libelle_qualification_obs": "Non qualifiée",
            }
        ]
    )

    observation = await _strasbourg(client, DISCHARGE).async_update()

    assert observation.value == 1410.0
    assert observation.change_1h is None
