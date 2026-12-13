"""Tests for a station's own history of readings (providers/history.py)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.hydro_monitor.providers.history import ObservationHistory

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _store(data=None) -> MagicMock:
    store = MagicMock()
    store.async_load = AsyncMock(return_value=data)
    store.async_delay_save = MagicMock()

    return store


def test_readings_are_kept_oldest_first() -> None:
    history = ObservationHistory(None, 31)

    history.add(T0 + timedelta(hours=1), 2.0)
    history.add(T0, 1.0)

    assert history.points() == [(T0, 1.0), (T0 + timedelta(hours=1), 2.0)]


def test_a_known_timestamp_is_ignored() -> None:
    """Test the service showing the same reading again adds nothing."""
    history = ObservationHistory(None, 31)

    assert history.add(T0, 1.0) is True
    assert history.add(T0, 99.0) is False
    assert history.points() == [(T0, 1.0)]


def test_readings_older_than_the_window_are_dropped() -> None:
    history = ObservationHistory(None, 31)
    history.add(T0, 1.0)
    history.add(T0 + timedelta(days=30), 2.0)
    assert len(history.points()) == 2

    history.add(T0 + timedelta(days=32), 3.0)

    assert [value for _t, value in history.points()] == [2.0, 3.0]


def test_a_changed_reading_is_scheduled_for_saving() -> None:
    store = _store()
    history = ObservationHistory(store, 31)

    history.add(T0, 1.0)
    history.add(T0, 1.0)  # not new: no second save

    store.async_delay_save.assert_called_once()
    saved = store.async_delay_save.call_args.args[0]()
    assert saved == {"points": [[T0.timestamp(), 1.0]]}


@pytest.mark.asyncio
async def test_the_history_survives_a_restart() -> None:
    first = ObservationHistory(store := _store(), 31)
    first.add(T0, 1.0)
    first.add(T0 + timedelta(minutes=30), 1.5)
    kept = store.async_delay_save.call_args.args[0]()

    second = ObservationHistory(_store(kept), 31)
    await second.async_load()

    assert second.points() == first.points()


@pytest.mark.asyncio
async def test_it_is_loaded_only_once() -> None:
    store = _store({"points": [[T0.timestamp(), 1.0]]})
    history = ObservationHistory(store, 31)

    await history.async_load()
    await history.async_load()

    store.async_load.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stored",
    [None, {}, {"points": "x"}, {"points": 5}, "x", {"points": [None, "a", [1], ["x", 2]]}],
)
async def test_a_corrupt_store_gives_an_empty_history(stored: object) -> None:
    history = ObservationHistory(_store(stored), 31)

    await history.async_load()

    assert history.points() == []


@pytest.mark.asyncio
async def test_good_points_survive_bad_neighbours() -> None:
    history = ObservationHistory(
        _store({"points": [[T0.timestamp(), 1.0], ["x", 2], [1, None], [T0.timestamp() + 60, 3]]}),
        31,
    )

    await history.async_load()

    assert [value for _t, value in history.points()] == [1.0, 3.0]


@pytest.mark.asyncio
async def test_old_stored_points_are_dropped_on_load() -> None:
    history = ObservationHistory(
        _store(
            {
                "points": [
                    [T0.timestamp(), 1.0],
                    [(T0 + timedelta(days=40)).timestamp(), 2.0],
                ]
            }
        ),
        31,
    )

    await history.async_load()

    assert [value for _t, value in history.points()] == [2.0]


@pytest.mark.asyncio
async def test_without_a_store_it_lives_in_memory() -> None:
    history = ObservationHistory(None, 31)

    await history.async_load()
    history.add(T0, 1.0)

    assert history.points() == [(T0, 1.0)]
