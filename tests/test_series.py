"""Tests for the shared time-series maths (providers/series.py)."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.series import (
    as_float,
    observation_from_series,
    parse_timestamp,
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
