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
