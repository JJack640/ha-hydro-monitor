"""Map eHYD (Austria) rows to Hydro Monitor models."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from ...models import HydroMeasurementType, HydroObservation, HydroStation
from ..series import as_float, observation_from_series, parse_timestamp
from .const import (
    GROUNDWATER_MAX_AGE,
    GROUNDWATER_UNIT,
    INSTITUTION,
    INSTITUTION_FALLBACK_SERVICE,
    LICENSE_NAME,
    SURFACE_MAX_AGE,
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
) -> HydroObservation:
    """Map the collected readings (oldest first) of a station.

    The newest is the value; trends and extremes cover what has been collected
    so far (see providers/history.py). No 1-hour trend: the readings come in
    every half hour at best.
    """
    observation = observation_from_series(
        measurement_type, points, unit, hourly_trend=False
    )

    return replace(observation, quality_flag=STALE_FLAG) if stale else observation
