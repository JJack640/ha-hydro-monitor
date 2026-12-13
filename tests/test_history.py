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


def test_a_merge_thins_to_the_pace_of_the_live_readings() -> None:
    history = ObservationHistory(None, 31)
    start = datetime(2026, 12, 1, tzinfo=UTC)
    points = [(start + timedelta(minutes=5 * i), float(i)) for i in range(72)]  # 6 hours

    added = history.merge(points, timedelta(minutes=30))

    assert added == 12  # one per half hour
    assert [stamp for stamp, _ in history.points()] == [
        start + timedelta(minutes=30 * i) for i in range(12)
    ]


def test_a_merge_does_not_double_what_is_known_and_fills_gaps() -> None:
    history = ObservationHistory(None, 31)
    live = datetime(2026, 12, 1, 12, 10, tzinfo=UTC)
    history.add(live, 1.0)
    points = [
        (live - timedelta(minutes=10), 0.0),  # within 30 minutes of a live reading
        (live + timedelta(minutes=20), 2.0),  # too
        (live + timedelta(hours=2), 3.0),  # a gap: taken
    ]

    assert history.merge(points, timedelta(minutes=30)) == 1
    assert [value for _, value in history.points()] == [1.0, 3.0]
    assert history.merge(points, timedelta(minutes=30)) == 0  # again: nothing new


@pytest.mark.asyncio
async def test_a_merge_is_saved_and_pruned_like_a_reading() -> None:
    store = _store()
    history = ObservationHistory(store, 31)
    await history.async_load()
    old = T0 - timedelta(days=40)

    assert history.merge([(old, 1.0), (T0, 2.0)], timedelta(hours=1)) == 2

    assert history.points() == [(T0, 2.0)]  # 40 days older than the newest: dropped
    store.async_delay_save.assert_called_once()
    assert store.async_delay_save.call_args.args[0]() == {"points": [[T0.timestamp(), 2.0]]}

    store.async_delay_save.reset_mock()
    assert history.merge([(T0, 2.0)], timedelta(hours=1)) == 0
    store.async_delay_save.assert_not_called()  # nothing new, nothing to write


def test_add_many_adds_the_new_points_and_saves_once() -> None:
    store = _store()
    history = ObservationHistory(store, 31)
    history.add(T0, 1.0)
    store.async_delay_save.reset_mock()

    added = history.add_many(
        [(T0, 99.0), (T0 + timedelta(minutes=10), 2.0), (T0 + timedelta(minutes=20), 3.0)]
    )

    assert added == 2
    assert history.points() == [
        (T0, 1.0),
        (T0 + timedelta(minutes=10), 2.0),
        (T0 + timedelta(minutes=20), 3.0),
    ]
    store.async_delay_save.assert_called_once()


def test_add_many_without_news_saves_nothing() -> None:
    store = _store()
    history = ObservationHistory(store, 31)
    history.add_many([(T0, 1.0)])
    store.async_delay_save.reset_mock()

    assert history.add_many([(T0, 1.0)]) == 0
    assert history.add_many([]) == 0
    store.async_delay_save.assert_not_called()


def test_add_many_prunes_what_fell_out_of_the_window() -> None:
    history = ObservationHistory(None, 31)

    history.add_many([(T0, 1.0), (T0 + timedelta(days=40), 2.0)])

    assert history.points() == [(T0 + timedelta(days=40), 2.0)]


def test_compact_thins_the_old_points_and_keeps_the_recent_ones() -> None:
    history = ObservationHistory(None, 31)
    points = [(T0 + timedelta(minutes=10 * i), float(i)) for i in range(36)]  # 6 hours
    history.add_many(points)
    fine_after = T0 + timedelta(hours=3)

    dropped = history.compact(fine_after, timedelta(minutes=30))

    kept = history.points()
    before = [timestamp for timestamp, _ in kept if timestamp < fine_after]
    assert dropped == 12  # of the 18 older points, every third stays
    assert before == [T0 + timedelta(minutes=30 * i) for i in range(6)]
    assert [p for p in kept if p[0] >= fine_after] == [p for p in points if p[0] >= fine_after]


def test_compacting_again_changes_nothing() -> None:
    store = _store()
    history = ObservationHistory(store, 31)
    history.add_many([(T0 + timedelta(minutes=10 * i), float(i)) for i in range(36)])
    fine_after = T0 + timedelta(hours=3)
    history.compact(fine_after, timedelta(minutes=30))
    store.async_delay_save.reset_mock()
    kept = history.points()

    assert history.compact(fine_after, timedelta(minutes=30)) == 0
    assert history.points() == kept
    store.async_delay_save.assert_not_called()


def test_compacting_an_empty_history_is_harmless() -> None:
    assert ObservationHistory(None, 31).compact(T0, timedelta(minutes=30)) == 0
