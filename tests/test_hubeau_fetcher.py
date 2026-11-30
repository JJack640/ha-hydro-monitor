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
    client.async_get_latest = AsyncMock(
        return_value=fixtures.latest(fixtures.KEHL, grandeur)
    )
    client.async_get_history = AsyncMock(
        return_value=fixtures.history(fixtures.KEHL, grandeur)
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
    client.async_get_latest.assert_awaited_once_with(fixtures.KEHL, "H")
    client.async_get_history.assert_awaited_once_with(fixtures.KEHL, "H")


@pytest.mark.asyncio
async def test_discharge_update_asks_for_q() -> None:
    """Test discharge: Q, converted to m³/s, flagged "Douteuse"."""
    client = _client("Q")

    observation = await _fetcher(client, DISCHARGE).async_update()

    client.async_get_latest.assert_awaited_once_with(fixtures.KEHL, "Q")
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

    assert client.async_get_latest.await_count == 2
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
    client.async_get_latest.side_effect = HubeauConnectionError("down")

    with pytest.raises(HubeauConnectionError):
        await _fetcher(client).async_update()


@pytest.mark.asyncio
async def test_a_silent_station_gives_the_history_value() -> None:
    """Test no newest observation (None) falls back to the last hourly point."""
    client = _client()
    client.async_get_latest.return_value = None

    observation = await _fetcher(client).async_update()

    history = fixtures.history(fixtures.KEHL, "H")
    newest = max(history, key=lambda row: row["date_obs"])
    assert observation.value == newest["resultat_obs"] / 10
    assert observation.quality_flag is None


@pytest.mark.asyncio
async def test_a_station_without_any_data() -> None:
    """Test nothing at all: no value, the unit known."""
    client = _client()
    client.async_get_latest.return_value = None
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
    client.async_get_latest = hang

    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.fetcher."
            "UPDATE_BUDGET_SECONDS",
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
