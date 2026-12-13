"""Map eHYD (Austria) rows to Hydro Monitor models."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from ...models import (
    HydroMeasurementType,
    HydroObservation,
    HydroReference,
    HydroStation,
)
from ..series import as_float, observation_from_series, parse_timestamp
from .const import (
    DIAGRAM_TIMEZONE,
    GROUNDWATER_MAX_AGE,
    GROUNDWATER_UNIT,
    INSTITUTION,
    INSTITUTION_FALLBACK_SERVICE,
    LICENSE_NAME,
    MIN_STATISTICS_YEARS,
    SURFACE_MAX_AGE,
    THRESHOLD_NONE,
    TYPE_BY_PARAMETER,
)

STALE_FLAG = "stale"


def _now() -> datetime:
    """Return the current time (a function so that tests can fix it)."""
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Reading:
    """One reading of one station."""

    timestamp: datetime | None
    value: float | None
    unit: str | None
    # The service marks groundwater stations that have not transmitted lately.
    stale: bool = False


def _properties(row: dict[str, Any]) -> dict[str, Any]:
    properties = row.get("properties")

    return properties if isinstance(properties, dict) else {}


def station_number(row: dict[str, Any]) -> str | None:
    """Return the station number (`hzbnr`) as text, or None."""
    number = _properties(row).get("hzbnr")

    return str(number) if number not in (None, "") else None


def measurement_type_of(row: dict[str, Any], *, groundwater: bool) -> HydroMeasurementType | None:
    """Return what a row measures, or None for a quantity this provider ignores."""
    if groundwater:
        return HydroMeasurementType.GROUNDWATER_LEVEL

    return TYPE_BY_PARAMETER.get(str(_properties(row).get("parameter")))


def reading_from_ehyd(row: dict[str, Any], *, groundwater: bool) -> Reading:
    """Read the value, its time and unit from a row.

    A surface water row names its unit (`m³/s`, `cm`, `m ü.A`, or nothing when it
    has no value); a groundwater row has none and is in metres above sea level.
    Its time is a date: that day at 00:00 UTC.
    """
    properties = _properties(row)
    unit = properties.get("einheit")

    return Reading(
        timestamp=parse_timestamp(properties.get("zeitpunkt")),
        value=as_float(properties.get("wert")),
        unit=GROUNDWATER_UNIT
        if groundwater
        else (unit if isinstance(unit, str) and unit else None),
        stale=bool(properties.get("transp")) if groundwater else False,
    )


def delivers_now(row: dict[str, Any], *, groundwater: bool) -> bool:
    """Return whether a station has a recent value (and so is worth offering).

    A surface water station needs a value of the last day, a groundwater station
    one of the last week that is not marked stale.
    """
    reading = reading_from_ehyd(row, groundwater=groundwater)

    if reading.value is None or reading.timestamp is None or reading.stale:
        return False

    limit = GROUNDWATER_MAX_AGE if groundwater else SURFACE_MAX_AGE

    return _now() - reading.timestamp <= limit


def _service(properties: dict[str, Any], *, groundwater: bool) -> str:
    """Return the hydrographic service the reading comes from."""
    key = "bundesland" if groundwater else "hydrodienst"
    service = properties.get(key)

    return service if isinstance(service, str) and service else INSTITUTION_FALLBACK_SERVICE


def station_from_ehyd(
    row: dict[str, Any],
    measurement_type: HydroMeasurementType,
    distance_km: float | None = None,
) -> HydroStation:
    """Map a row of `pegel_aktuell` or `grundwasser_aktuell` to a station."""
    properties = _properties(row)
    groundwater = measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL
    code = station_number(row) or ""
    coordinates = (row.get("geometry") or {}).get("coordinates") or []
    longitude = as_float(coordinates[0]) if len(coordinates) >= 2 else None
    latitude = as_float(coordinates[1]) if len(coordinates) >= 2 else None
    service = _service(properties, groundwater=groundwater)
    waterbody = properties.get("gewaesser")
    link = properties.get("internet")

    return HydroStation(
        provider="ehyd",
        station_id=code,
        name=" ".join(str(properties.get("messstelle") or code).split()),
        measurement_types=(measurement_type,),
        latitude=latitude,
        longitude=longitude,
        country_code="AT",
        locality=properties.get("bundesland") if groundwater else None,
        waterbody=waterbody if isinstance(waterbody, str) and waterbody else None,
        operator=service,
        institution=f"{INSTITUTION} · {service}",
        license_name=LICENSE_NAME,
        source_url=link if isinstance(link, str) and link else None,
        distance_km=distance_km,
    )


def observation_from_ehyd(
    measurement_type: HydroMeasurementType,
    points: list[tuple[datetime, float]],
    unit: str | None,
    *,
    stale: bool = False,
    reference: HydroReference | None = None,
    reference_error: str | None = None,
    thresholds: dict[str, float] | None = None,
) -> HydroObservation:
    """Map the collected readings (oldest first) of a station.

    The newest is the value; trends and extremes cover what has been collected
    so far (see providers/history.py). No 1-hour trend: the readings come in
    every half hour at best. `reference` (groundwater: where the day's value
    stands among the years) and `thresholds` (gauges: the marks) are added as
    they are known.
    """
    observation = observation_from_series(
        measurement_type, points, unit, hourly_trend=False
    )

    return replace(
        observation,
        quality_flag=STALE_FLAG if stale else None,
        reference=reference,
        reference_error=reference_error,
        thresholds=thresholds or None,
    )


# ---- the website's diagram endpoints (history, thresholds, statistics) ----


def _local_time(text: Any) -> datetime | None:
    """Parse "2026-12-06 18:15:05" (Austrian local time) to UTC, to the minute."""
    if not isinstance(text, str):
        return None

    try:
        parsed = datetime.fromisoformat(text.strip())
    except ValueError:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(DIAGRAM_TIMEZONE))

    # Some gauges write the seconds as :05: the minute is what the readings have.
    return parsed.astimezone(UTC).replace(second=0, microsecond=0)


def points_from_surface_diagram(
    data: dict[str, Any],
) -> list[tuple[datetime, float]]:
    """Return the (time, value) points of a gauge's last 7 days."""
    times, values = data.get("categories"), data.get("data")

    if not isinstance(times, list) or not isinstance(values, list):
        return []

    points = []

    for text, raw in zip(times, values, strict=False):
        timestamp, value = _local_time(text), as_float(raw)

        if timestamp is not None and value is not None:
            points.append((timestamp, value))

    return points


def points_from_groundwater_diagram(
    data: dict[str, Any],
) -> list[tuple[datetime, float]]:
    """Return the (day, value) points of a groundwater station's last 30 days.

    A day is that day at 00:00 UTC, like the live reading (see `reading_from_ehyd`).
    """
    days, values = data.get("points_in_time"), data.get("values")

    if not isinstance(days, list) or not isinstance(values, list):
        return []

    points = []

    for text, raw in zip(days, values, strict=False):
        timestamp, value = parse_timestamp(text), as_float(raw)

        if timestamp is not None and value is not None:
            points.append((timestamp, value))

    return points


# The marks of a gauge: the service's field -> the name shown as an attribute.
_THRESHOLD_FIELDS = {
    "niedrigwasser": "low_water",
    "mittelwasser": "mean_water",
    "erhmittelwasser": "elevated_mean_water",
    "hochwasser1": "flood_1",
    "hochwasser2": "flood_2",
    "hochwasser3": "flood_3",
}


def thresholds_from_diagram(data: dict[str, Any]) -> dict[str, float]:
    """Return the marks a gauge has (low water, mean water, flood marks).

    A mark that does not exist is written as 100000 or left empty; it is dropped.
    """
    thresholds = {}

    for field, name in _THRESHOLD_FIELDS.items():
        value = as_float(data.get(field))

        if value is not None and value < THRESHOLD_NONE:
            thresholds[name] = value

    return thresholds


def _calendar_day(days: Any, day: date) -> int | None:
    """Return the index of a month and day in the diagram's list of dates.

    The list is the 365 days of one year (without 29 February): 29 February
    uses 28 February.
    """
    if not isinstance(days, list):
        return None

    number = 28 if (day.month, day.day) == (2, 29) else day.day
    suffix = f"-{day.month:02d}-{number:02d}"

    for index, text in enumerate(days):
        if isinstance(text, str) and text.endswith(suffix):
            return index

    return None


def _day_in_year(year: int, day: date) -> date:
    """Return the month and day in another year (29 February -> 28 February)."""
    try:
        return date(year, day.month, day.day)
    except ValueError:
        return date(year, day.month, 28)


def reference_from_longterm(
    data: dict[str, Any] | None, day: date, unit: str | None
) -> tuple[HydroReference | None, str | None]:
    """Build the reference of a calendar day from a station's statistics.

    The service publishes, per calendar day of the year, the minimum, maximum,
    mean and 5th and 95th percentile over the years the station has been
    measuring. They make a coarse table (0, 5, 50, 95, 100): the middle is the
    mean, not the median. Returns the reference, or None and the reason.
    """
    if not data:
        return None, "the service has no statistics for this station"

    first, last = data.get("data_from"), data.get("data_till")

    if not isinstance(first, int) or not isinstance(last, int):
        return None, "the service does not say which years its statistics cover"

    years = last - first + 1
    index = _calendar_day(data.get("points_in_time_historisch"), day)

    def at(name: str) -> float | None:
        series = data.get(name)

        if index is None or not isinstance(series, list) or index >= len(series):
            return None

        return as_float(series[index])

    values = [at(name) for name in ("min_data", "p5_data", "mit_data", "p95_data", "max_data")]

    if any(value is None for value in values):
        return None, (
            "the service publishes no statistics for this station "
            f"(measured {years} years)"
        )

    low, p5, mean, p95, high = (float(value) for value in values)  # type: ignore[arg-type]

    if years < MIN_STATISTICS_YEARS:
        return None, f"only {years} years of statistics, at least {MIN_STATISTICS_YEARS} needed"

    if not low <= p5 <= mean <= p95 <= high:
        return None, "the statistics of this day are inconsistent"

    years_of_maximum = data.get("max_year")
    year = (
        as_float(years_of_maximum[index])
        if isinstance(years_of_maximum, list) and index < len(years_of_maximum)
        else None
    )
    maximum_date = _day_in_year(int(year) if year else last, day)

    return (
        HydroReference(
            quantity="calendar-day statistics (middle: mean)",
            unit=unit,
            days=round(years * 365.25),
            years=float(years),
            start=date(first, 1, 1),
            end=date(last, 12, 31),
            median=mean,
            minimum=low,
            maximum=high,
            maximum_date=maximum_date,
            percentiles=((0.0, low), (5.0, p5), (50.0, mean), (95.0, p95), (100.0, high)),
            reliable_up_to=95.0,
        ),
        None,
    )
