"""Tests for the shared time-series maths (providers/series.py)."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.series import (
    as_float,
    observation_from_series,
    parse_timestamp,
    rate_over_last_hour,
)

WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
NEWEST = datetime(2026, 11, 22, 12, 0, tzinfo=UTC)


def _hours_ago(hours: float, value: float) -> tuple[datetime, float]:
    return (NEWEST - timedelta(hours=hours), value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(1, 1.0), ("2.5", 2.5), (None, None), ("x", None), (math.nan, None), (math.inf, None)],
)
def test_as_float(value: object, expected: float | None) -> None:
    """Test only finite numbers come through."""
    assert as_float(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-11-22T13:00:00+01:00", datetime(2026, 11, 22, 12, 0, tzinfo=UTC)),
        ("2026-11-22T12:00:00Z", datetime(2026, 11, 22, 12, 0, tzinfo=UTC)),
        ("2026-11-22T12:00:00", datetime(2026, 11, 22, 12, 0, tzinfo=UTC)),
        ("not a time", None),
        (None, None),
        (1795320000000, None),
    ],
)
def test_parse_timestamp(value: object, expected: datetime | None) -> None:
    """Test offsets are converted, a missing offset means UTC, junk is None."""
    assert parse_timestamp(value) == expected


def test_empty_series_keeps_the_unit() -> None:
    """Test no points give an observation without a value."""
    observation = observation_from_series(WATER_LEVEL, [], "cm")

    assert observation.value is None
    assert observation.unit == "cm"
    assert observation.observed_on is None
    assert observation.sample_count == 0


def test_newest_point_is_the_value_whatever_the_order() -> None:
    """Test points need not be sorted."""
    observation = observation_from_series(
        WATER_LEVEL, [_hours_ago(0, 30.0), _hours_ago(25, 20.0), _hours_ago(2, 28.0)], "cm"
    )

    assert observation.value == 30.0
    assert observation.observed_on == NEWEST
    assert observation.sample_count == 3


def test_trend_is_the_difference_of_24_hour_means() -> None:
    """Test the 24 hours up to the newest point against the 24 hours before."""
    observation = observation_from_series(
        WATER_LEVEL,
        [
            _hours_ago(47, 20.0),
            _hours_ago(30, 24.0),  # earlier window: mean 22
            _hours_ago(10, 50.0),
            _hours_ago(0, 30.0),  # current window: mean 40
        ],
        "cm",
    )

    assert observation.change_1d == pytest.approx(18.0)
    assert observation.change_7d is None  # nothing a week back


def test_weekly_trend_needs_data_a_week_back() -> None:
    """Test the 7-day change compares with the day ending a week earlier."""
    observation = observation_from_series(
        WATER_LEVEL, [_hours_ago(7 * 24 + 5, 10.0), _hours_ago(0, 25.0)], "cm"
    )

    assert observation.change_7d == pytest.approx(15.0)


def test_extremes_cover_the_last_30_days_only() -> None:
    """Test older points are counted but do not set the extremes."""
    observation = observation_from_series(
        WATER_LEVEL,
        [_hours_ago(24 * 40, 500.0), _hours_ago(24 * 10, 5.0), _hours_ago(0, 30.0)],
        "cm",
    )

    assert observation.minimum_30d == 5.0
    assert observation.maximum_30d == 30.0
    assert observation.sample_count == 3


# --- the 1-hour trend ------------------------------------------------------------


def _every(minutes: int, count: int, start: float, per_hour: float):
    """Points every `minutes`, the newest at NEWEST, rising `per_hour` an hour."""
    return [
        (
            NEWEST - timedelta(minutes=minutes * (count - 1 - index)),
            start + per_hour * minutes * index / 60,
        )
        for index in range(count)
    ]


def test_a_steady_rise_gives_its_rate() -> None:
    """Test a river rising 125 cm an hour shows 125, however long the series is."""
    points = _every(10, 60, 100.0, 125.0)  # ten hours at 10-minute steps

    assert rate_over_last_hour(points) == pytest.approx(125.0)


def test_a_flat_series_is_zero_and_a_fall_is_negative() -> None:
    assert rate_over_last_hour(_every(15, 12, 50.0, 0.0)) == pytest.approx(0.0)
    assert rate_over_last_hour(_every(15, 12, 50.0, -3.0)) == pytest.approx(-3.0)


def test_only_the_last_hour_counts() -> None:
    """Test an old, flat stretch does not dilute a recent rise (the 12-hour trap)."""
    flat = _every(10, 66, 100.0, 0.0)[:60]
    rising = [
        (NEWEST - timedelta(minutes=10 * (5 - index)), 100.0 + 20.0 * index)
        for index in range(6)
    ]
    points = sorted({*flat, *rising}, key=lambda point: point[0])

    # 20 per 10 minutes = 120 an hour over the last hour.
    assert rate_over_last_hour(points) == pytest.approx(120.0)


def test_noise_is_averaged_not_amplified() -> None:
    """Test a fitted line is steadier than two single readings."""
    wobble = [1.0, -1.0, 1.0, -1.0, 1.0, -1.0, 1.0]
    points = [
        (NEWEST - timedelta(minutes=10 * (6 - index)), 100.0 + wobble[index])
        for index in range(7)
    ]

    # Two single readings would say 12 an hour; the fitted line stays far below.
    assert abs(rate_over_last_hour(points)) < 3.0


def test_an_hourly_station_uses_its_newest_four_points() -> None:
    """Test a station publishing hourly still gets a trend."""
    points = _every(60, 8, 10.0, 2.0)

    assert rate_over_last_hour(points) == pytest.approx(2.0)


def test_too_few_or_too_spread_points_give_nothing() -> None:
    assert rate_over_last_hour([]) is None
    assert rate_over_last_hour(_every(10, 3, 1.0, 1.0)) is None
    # Four points three hours apart span nine hours: not an hourly trend.
    assert rate_over_last_hour(_every(180, 4, 1.0, 1.0)) is None


@pytest.fixture(autouse=False)
def now_is_newest(monkeypatch):
    """Fix the clock at the newest test point (the fixtures are not from today)."""
    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now", lambda: NEWEST
    )


def test_observation_from_series_fills_the_hourly_trend(now_is_newest) -> None:
    points = _every(10, 60, 100.0, 12.0)

    assert observation_from_series(WATER_LEVEL, points, "cm").change_1h == (
        pytest.approx(12.0)
    )
    assert observation_from_series(
        WATER_LEVEL, points, "cm", hourly_trend=False
    ).change_1h is None


def test_a_stale_measurement_has_no_hourly_trend(monkeypatch) -> None:
    """Test no "rate within the last hour" for data that is days old."""
    points = _every(10, 60, 100.0, 12.0)
    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now",
        lambda: NEWEST + timedelta(days=5),
    )

    observation = observation_from_series(WATER_LEVEL, points, "cm")

    assert observation.change_1h is None
    assert observation.value is not None  # the value and the other trends stay


def test_the_hourly_trend_tolerates_a_delay_of_a_few_hours(monkeypatch) -> None:
    points = _every(10, 60, 100.0, 12.0)
    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now",
        lambda: NEWEST + timedelta(hours=2, minutes=50),
    )

    assert observation_from_series(WATER_LEVEL, points, "cm").change_1h is not None

    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now",
        lambda: NEWEST + timedelta(hours=3, minutes=10),
    )

    assert observation_from_series(WATER_LEVEL, points, "cm").change_1h is None
