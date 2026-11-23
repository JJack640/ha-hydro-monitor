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


def observation_from_series(
    measurement_type: HydroMeasurementType,
    points: list[tuple[datetime, float]],
    unit: str | None,
) -> HydroObservation:
    """Map the newest point and calculate trends and extremes.

    `points` are (aware datetime, value) pairs in any order. `value` is the
    newest one. The trends are the difference between the mean of the last
    24 hours and the mean of the 24 hours one day (one week) earlier; the
    extremes are the lowest and highest raw values of the last 30 days.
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
        minimum_30d=min(window),
        maximum_30d=max(window),
        sample_count=len(valid),
    )
