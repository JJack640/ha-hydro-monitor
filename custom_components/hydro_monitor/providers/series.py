"""Turn a raw measurement series into an observation.

Shared by the providers that deliver a time series of raw values (PEGELONLINE,
Hub'Eau): the newest value, trends, 30-day extremes and the sample count are
calculated here, the provider only parses its own response format.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from ..models import HydroMeasurementType, HydroObservation

# Trends compare the mean of the last 24 hours with the mean of the 24 hours
# a day (a week) earlier, not two single readings. Tidal gauges swing by
# several metres twice a day, so two readings only tell the phase of the tide;
# daily means hold on to the level. It also matches NIWIS, whose series are
# daily values. Measured at Hamburg St. Pauli: the spread of the 1-day change
# halves compared with two single readings.
TREND_WINDOW: Final = timedelta(hours=24)

EXTREMES_WINDOW: Final = timedelta(days=30)

# The 1-hour trend is the slope of a line fitted to the measurements of the last
# hour. A mean over many hours would hide a flood rise (12-hour smoothing showed
# 6 cm/h on a day the river rose 125 cm/h); two single readings would show every
# bit of noise. A station that publishes hourly has no four points within an
# hour: its newest four points count, as long as they span at most six hours.
HOURLY_TREND_WINDOW: Final = timedelta(hours=1)
HOURLY_TREND_MIN_POINTS: Final = 4
HOURLY_TREND_MAX_SPAN: Final = timedelta(hours=6)
# A rate "within the last hour" of a measurement that is days old would be
# misleading (a gauge that reports once a day, a station that fell silent).
HOURLY_TREND_MAX_AGE: Final = timedelta(hours=3)


def _now() -> datetime:
    """Return the current time (a function so that tests can fix it)."""
    return datetime.now(UTC)


def as_float(value: Any) -> float | None:
    """Convert a value to a finite float."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None

    return result if math.isfinite(result) else None


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp into an aware UTC datetime.

    A timestamp with an offset (PEGELONLINE writes +01:00 / +02:00) is
    converted; one without is taken as UTC.
    """
    if not isinstance(value, str):
        return None

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)

    return parsed.astimezone(UTC)


def rate_over_last_hour(points: list[tuple[datetime, float]]) -> float | None:
    """Return the change per hour at the end of a series, or None.

    `points` are (aware datetime, value) pairs sorted by time. The result is the
    slope of the least-squares line through the points of the last hour before
    the newest one, times one hour (in the unit of the values per hour). Fewer
    than `HOURLY_TREND_MIN_POINTS` points in that hour: the newest points of
    that number, if they span at most `HOURLY_TREND_MAX_SPAN`; otherwise None.
    """
    if len(points) < HOURLY_TREND_MIN_POINTS:
        return None

    newest = points[-1][0]
    window = [point for point in points if point[0] > newest - HOURLY_TREND_WINDOW]

    if len(window) < HOURLY_TREND_MIN_POINTS:
        window = points[-HOURLY_TREND_MIN_POINTS:]

        if newest - window[0][0] > HOURLY_TREND_MAX_SPAN:
            return None

    seconds = [(timestamp - newest).total_seconds() for timestamp, _value in window]
    mean_time = math.fsum(seconds) / len(window)
    mean_value = math.fsum(value for _timestamp, value in window) / len(window)
    variance = math.fsum((second - mean_time) ** 2 for second in seconds)

    if variance == 0:
        return None

    covariance = math.fsum(
        (second - mean_time) * (value - mean_value)
        for second, (_timestamp, value) in zip(seconds, window, strict=True)
    )

    return covariance / variance * 3600


def observation_from_series(
    measurement_type: HydroMeasurementType,
    points: list[tuple[datetime, float]],
    unit: str | None,
    *,
    hourly_trend: bool = True,
) -> HydroObservation:
    """Map the newest point and calculate trends and extremes.

    `points` are (aware datetime, value) pairs in any order. `value` is the
    newest one. The trends are the difference between the mean of the last
    24 hours and the mean of the 24 hours one day (one week) earlier; the
    extremes are the lowest and highest raw values of the last 30 days. The
    1-hour trend (`hourly_trend`; off for series that are not published every
    few minutes) is `rate_over_last_hour`, and only for a fresh measurement (at
    most `HOURLY_TREND_MAX_AGE` old).
    """
    if not points:
        return HydroObservation(measurement_type, None, unit, None, sample_count=0)

    valid = sorted(points, key=lambda point: point[0])
    timestamps = [timestamp for timestamp, _value in valid]
    values = [value for _timestamp, value in valid]
    observed_at, value = valid[-1]

    def mean_between(start: datetime, end: datetime) -> float | None:
        """Return the mean of the values in the window (start, end]."""
        window = values[bisect_right(timestamps, start) : bisect_right(timestamps, end)]

        return math.fsum(window) / len(window) if window else None

    current_mean = mean_between(observed_at - TREND_WINDOW, observed_at)

    def change_since(days: int) -> float | None:
        """Return the change of the 24-hour mean against `days` earlier."""
        end = observed_at - timedelta(days=days)
        earlier_mean = mean_between(end - TREND_WINDOW, end)

        if current_mean is None or earlier_mean is None:
            return None

        return current_mean - earlier_mean

    window = [
        candidate
        for timestamp, candidate in valid
        if timestamp >= observed_at - EXTREMES_WINDOW
    ]

    return HydroObservation(
        measurement_type,
        value,
        unit,
        observed_at,
        change_1d=change_since(1),
        change_7d=change_since(7),
        change_1h=(
            rate_over_last_hour(valid)
            if hourly_trend and _now() - observed_at <= HOURLY_TREND_MAX_AGE
            else None
        ),
        minimum_30d=min(window),
        maximum_30d=max(window),
        sample_count=len(valid),
    )
