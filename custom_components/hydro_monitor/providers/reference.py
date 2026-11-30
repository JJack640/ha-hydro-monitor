"""Place a reading in the history of its own station.

A water level of 0.27 m means nothing on its own: it is a marked low water on
one river and a dry bed on another. From a long series of daily values this
module builds a compact table of percentiles and reads two things from it: the
**rank** of a value (the share of days that were lower) and a **class** that
names the part of the history it falls in.

Nothing here knows a provider; the provider chooses and filters the series.

The rank is a non-exceedance percentile: 8 means "lower than 92 % of the days",
that is low water. Hydrologists' Q95 is the opposite (the flow exceeded 95 % of
the time, also low water), so the two numbers read in opposite directions.

The classes are a convention of this project, not official indices: the French
regulations describe low water by the QMNA5 and the VCNx and floods by return
periods fitted to annual maxima, none of which are percentiles of a daily series.
"""

from __future__ import annotations

import bisect
from datetime import date
from typing import Any, Final

from ..models import HydroReference

# Fewer days than this (three years) say too little about a station: the 99th
# percentile of two years rests on seven days.
MIN_DAYS: Final = 1095

# A percentile only means something with this many days above it.
SUPPORT_DAYS: Final = 10

# The table: every whole percentile plus a finer grid at both ends.
PERCENTILE_POINTS: Final = tuple(
    sorted({0.0, 0.1, 0.5, *(float(p) for p in range(1, 100)), 99.5, 99.9, 100.0})
)

# (rank below which the class applies, class). Above the last: "extreme".
_CLASS_BOUNDS: Final = (
    (5.0, "very_low"),
    (25.0, "low"),
    (75.0, "normal"),
    (90.0, "elevated"),
    (99.0, "high"),
    (99.9, "very_high"),
)
HISTORY_CLASS_OPTIONS: Final = [name for _bound, name in _CLASS_BOUNDS] + ["extreme"]


def _percentile(ordered: list[float], percentile: float) -> float:
    """Return a percentile of sorted values, interpolating between neighbours."""
    position = percentile / 100 * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)

    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def reliable_up_to(days: int) -> float:
    """Return the highest tabulated percentile with `SUPPORT_DAYS` days above it."""
    # Rounded: 50 days * (1 - 80/100) is 9.999999999999998 in floating point.
    supported = [
        point
        for point in PERCENTILE_POINTS
        if round(days * (100 - point) / 100, 6) >= SUPPORT_DAYS
    ]

    return max(supported) if supported else 50.0


def build_reference(
    values: list[tuple[date, float]],
    *,
    quantity: str,
    unit: str | None,
    excluded: int = 0,
) -> HydroReference | None:
    """Build the table from daily (date, value) pairs, or None if too short."""
    if len(values) < MIN_DAYS:
        return None

    by_date = sorted(values)
    ordered = sorted(value for _day, value in by_date)
    start, end = by_date[0][0], by_date[-1][0]
    maximum = ordered[-1]
    maximum_date = next(day for day, value in by_date if value == maximum)

    return HydroReference(
        quantity=quantity,
        unit=unit,
        days=len(by_date),
        years=round((end - start).days / 365.25, 1),
        start=start,
        end=end,
        median=_percentile(ordered, 50),
        minimum=ordered[0],
        maximum=maximum,
        maximum_date=maximum_date,
        percentiles=tuple((point, _percentile(ordered, point)) for point in PERCENTILE_POINTS),
        reliable_up_to=reliable_up_to(len(by_date)),
        excluded=excluded,
    )


def rank(reference: HydroReference, value: float) -> float:
    """Return the share of days (0 to 100) that were lower than a value.

    Interpolates between the tabulated percentiles; at or below the minimum it is
    0, at or above the maximum 100.
    """
    points = reference.percentiles
    values = [point_value for _percentile_, point_value in points]

    if value <= values[0]:
        return 0.0

    if value >= values[-1]:
        return 100.0

    index = bisect.bisect_left(values, value)
    lower_percentile, lower_value = points[index - 1]
    upper_percentile, upper_value = points[index]

    return lower_percentile + (value - lower_value) / (upper_value - lower_value) * (
        upper_percentile - lower_percentile
    )


def history_class(rank_value: float) -> str:
    """Return the class of a rank (see `HISTORY_CLASS_OPTIONS`)."""
    for bound, name in _CLASS_BOUNDS:
        if rank_value < bound:
            return name

    return "extreme"


def to_dict(reference: HydroReference) -> dict[str, Any]:
    """Return a JSON-friendly form of a reference (for Home Assistant's storage)."""
    return {
        "quantity": reference.quantity,
        "unit": reference.unit,
        "days": reference.days,
        "years": reference.years,
        "start": reference.start.isoformat(),
        "end": reference.end.isoformat(),
        "median": reference.median,
        "minimum": reference.minimum,
        "maximum": reference.maximum,
        "maximum_date": reference.maximum_date.isoformat(),
        "percentiles": [list(point) for point in reference.percentiles],
        "reliable_up_to": reference.reliable_up_to,
        "excluded": reference.excluded,
    }


def from_dict(data: dict[str, Any]) -> HydroReference | None:
    """Read a reference back; None if the stored form is unusable."""
    try:
        return HydroReference(
            quantity=str(data["quantity"]),
            unit=data["unit"],
            days=int(data["days"]),
            years=float(data["years"]),
            start=date.fromisoformat(data["start"]),
            end=date.fromisoformat(data["end"]),
            median=float(data["median"]),
            minimum=float(data["minimum"]),
            maximum=float(data["maximum"]),
            maximum_date=date.fromisoformat(data["maximum_date"]),
            percentiles=tuple(
                (float(percentile), float(value)) for percentile, value in data["percentiles"]
            ),
            reliable_up_to=float(data["reliable_up_to"]),
            excluded=int(data.get("excluded", 0)),
        )
    except (KeyError, TypeError, ValueError):
        return None
