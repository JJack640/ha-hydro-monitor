"""Map Rijkswaterstaat (Netherlands) answers to Hydro Monitor models."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from ...models import HydroMeasurementType, HydroObservation, HydroStation
from ..series import as_float, observation_from_series, parse_timestamp
from .const import (
    COMPARTMENT,
    DATUM_PREFERENCE,
    DISPLAY_UNIT_BY_TYPE,
    INSTITUTION,
    INVALID_QUALITY_CODE,
    LICENSE_NAME,
    MAX_AGE,
    QUANTITY_BY_TYPE,
    REQUEST_UNIT_BY_TYPE,
    SOURCE_URL,
    TIDE_MIN_COVERAGE,
    TIDE_MIN_SWING_BY_TYPE,
    TIDE_MIN_SWING_SHARE,
    TIDE_MIN_TURNS,
    TIDE_WINDOW,
    VALUE_RANGE_BY_TYPE,
)

TIDAL_FLAG = "tidal"


def _now() -> datetime:
    """Return the current time (a function so that tests can fix it)."""
    return datetime.now(UTC)


def _code(group: dict[str, Any], *path: str) -> str | None:
    """Return the `Code` of a nested metadata object, or None."""
    node: Any = group

    for key in path:
        node = node.get(key) if isinstance(node, dict) else None

    code = node.get("Code") if isinstance(node, dict) else None

    return code if isinstance(code, str) and code else None


def code_of(group: dict[str, Any]) -> str | None:
    """Return the location code of an observation group."""
    return _code(group, "Locatie")


def datum_of(group: dict[str, Any]) -> str | None:
    """Return the datum a level is measured against (NAP, MSL, TAW), or None."""
    datum = _code(group, "AquoMetadata", "Hoedanigheid")

    return datum if datum and datum != "NVT" else None


def points_of(
    group: dict[str, Any], measurement_type: HydroMeasurementType
) -> list[tuple[datetime, float]]:
    """Return the usable (time, value) points of a group, oldest first.

    Dropped: a value that is missing or outside the plausible range (the
    service writes 99999 where there is none), and one with quality code 99
    ("invalid").
    """
    low, high = VALUE_RANGE_BY_TYPE[measurement_type]
    points = []

    for item in group.get("MetingenLijst") or []:
        if not isinstance(item, dict):
            continue

        metadata = item.get("WaarnemingMetadata")
        quality = metadata.get("Kwaliteitswaardecode") if isinstance(metadata, dict) else None
        timestamp = parse_timestamp(item.get("Tijdstip"))
        measurement = item.get("Meetwaarde")
        value = as_float(measurement.get("Waarde_Numeriek")) if isinstance(measurement, dict) else None

        if (
            timestamp is None
            or value is None
            or not low <= value <= high
            or str(quality) == INVALID_QUALITY_CODE
        ):
            continue

        points.append((timestamp, value))

    return sorted(points)


def _datum_rank(datum: str | None) -> int:
    return DATUM_PREFERENCE.index(datum) if datum in DATUM_PREFERENCE else len(DATUM_PREFERENCE)


def pick_group(
    groups: list[dict[str, Any]],
    measurement_type: HydroMeasurementType,
    *,
    datum: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Return the group to use for a location, or None.

    A location has one group per combination it ever had (instrument, method,
    datum), most of them years old, and a few current ones; some are the same
    level against two datums (Maastricht: NAP and TAW, 233 cm apart). Only groups
    of the asked quantity count (an answer can mix water level and discharge). With a
    `datum` only groups of that datum count (the entry keeps the one it started
    with). Otherwise a group with a value of the last day beats an old one, then
    the preferred datum (NAP first), then the newest value, then the most points.
    """
    now = now or _now()
    candidates = []

    for group in groups:
        # An answer for several quantities mixes their groups.
        if _code(group, "AquoMetadata", "Grootheid") != QUANTITY_BY_TYPE[measurement_type]:
            continue

        points = points_of(group, measurement_type)

        if not points or (datum is not None and datum_of(group) != datum):
            continue

        newest = points[-1][0]
        candidates.append((group, newest, len(points), now - newest <= MAX_AGE))

    if not candidates:
        return None

    candidates.sort(
        key=lambda item: (
            not item[3],
            _datum_rank(datum_of(item[0])) if datum is None else 0,
            -item[1].timestamp(),
            -item[2],
        )
    )

    return candidates[0][0]


def delivers_now(
    groups: list[dict[str, Any]],
    measurement_type: HydroMeasurementType,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Return the group of a location that has a value of the last day, or None."""
    now = now or _now()
    group = pick_group(groups, measurement_type, now=now)

    if group is None:
        return None

    return group if now - points_of(group, measurement_type)[-1][0] <= MAX_AGE else None


def locations_by_type(
    catalog: dict[str, Any],
) -> dict[HydroMeasurementType, dict[str, dict[str, Any]]]:
    """Return the catalogue's locations that have each quantity, by code.

    Only surface water, and a discharge only in m³/s (some are in m³/d).
    """
    metadata_type: dict[int, HydroMeasurementType] = {}

    for metadata in catalog.get("AquoMetadataLijst") or []:
        compartment = _code(metadata, "Compartiment")
        quantity = _code(metadata, "Grootheid")
        unit = _code(metadata, "Eenheid")

        for measurement_type, name in QUANTITY_BY_TYPE.items():
            if (
                compartment == COMPARTMENT
                and quantity == name
                and unit == REQUEST_UNIT_BY_TYPE[measurement_type]
            ):
                metadata_type[metadata.get("AquoMetadata_MessageID")] = measurement_type

    locations = {
        location.get("Locatie_MessageID"): location
        for location in catalog.get("LocatieLijst") or []
        if isinstance(location.get("Code"), str)
    }
    found: dict[HydroMeasurementType, dict[str, dict[str, Any]]] = {
        measurement_type: {} for measurement_type in QUANTITY_BY_TYPE
    }

    for link in catalog.get("AquoMetadataLocatieLijst") or []:
        measurement_type = metadata_type.get(link.get("AquoMetaData_MessageID"))
        location = locations.get(link.get("Locatie_MessageID"))

        if measurement_type is not None and location is not None:
            found[measurement_type][location["Code"]] = location

    return found


def station_from_rws(
    location: dict[str, Any],
    measurement_types: tuple[HydroMeasurementType, ...],
    *,
    datum: str | None = None,
    distance_km: float | None = None,
) -> HydroStation:
    """Map a location (catalogue entry or the `Locatie` of an answer) to a station.

    `datum` is what a water level is measured against (NAP, MSL or TAW).
    """
    code = str(location.get("Code") or "")
    name = " ".join(str(location.get("Naam") or code).split())

    return HydroStation(
        provider="rws",
        station_id=code,
        name=name,
        measurement_types=measurement_types,
        latitude=as_float(location.get("Lat")),
        longitude=as_float(location.get("Lon")),
        country_code="NL",
        elevation_system=datum,
        operator=INSTITUTION,
        institution=INSTITUTION,
        source_url=SOURCE_URL,
        license_name=LICENSE_NAME,
        distance_km=distance_km,
    )


def is_tidal(
    points: list[tuple[datetime, float]], measurement_type: HydroMeasurementType
) -> bool:
    """Return whether a series has the swing of a tide in its last 24 hours.

    A tidal gauge turns about four times a day by metres, a river gauge once or
    twice by a flood wave. The turns are counted with a minimum swing (20 cm, or
    1 m³/s, and 30 % of the range) so that noise does not count, and only when at
    least 20 hours are known. A canal pumped in a daily rhythm can look like a
    tide: the value stays, only the trends are left out.
    """
    if not points:
        return False

    newest = points[-1][0]
    window = [value for timestamp, value in points if timestamp > newest - TIDE_WINDOW]
    first = next(timestamp for timestamp, _ in points if timestamp > newest - TIDE_WINDOW)

    if newest - first < TIDE_MIN_COVERAGE or len(window) < 8:
        return False

    swing = max(
        TIDE_MIN_SWING_BY_TYPE[measurement_type],
        TIDE_MIN_SWING_SHARE * (max(window) - min(window)),
    )
    high = low = window[0]
    direction = 0
    turns = 0

    for value in window[1:]:
        if direction == 0:
            if value - low >= swing:
                direction, high = 1, value
            elif high - value >= swing:
                direction, low = -1, value
            else:
                high, low = max(high, value), min(low, value)
        elif direction == 1:
            if value > high:
                high = value
            elif high - value >= swing:
                direction, low = -1, value
                turns += 1
        elif value < low:
            low = value
        elif value - low >= swing:
            direction, high = 1, value
            turns += 1

    return turns >= TIDE_MIN_TURNS


def observation_from_rws(
    measurement_type: HydroMeasurementType,
    points: list[tuple[datetime, float]],
) -> HydroObservation:
    """Map the history (oldest first) of a location.

    The newest point is the value; trends and extremes come from the same maths
    as the other time-series providers, with the 1-hour trend (a point every 10
    minutes). A tidal gauge keeps its value and its 30-day extremes but gets no
    trends: they would only tell the phase of the tide.
    """
    observation = observation_from_series(
        measurement_type, points, DISPLAY_UNIT_BY_TYPE[measurement_type], hourly_trend=True
    )

    if not is_tidal(points, measurement_type):
        return observation

    return replace(
        observation,
        change_1h=None,
        change_1d=None,
        change_7d=None,
        quality_flag=TIDAL_FLAG,
    )
