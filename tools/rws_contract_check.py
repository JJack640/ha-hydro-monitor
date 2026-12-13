"""Check that the live Rijkswaterstaat (Netherlands) service still looks as expected.

The WaterWebservices of Rijkswaterstaat are a public JSON service with a new host
(the old one now redirects to a project page), a 95 % uptime promise and no
version. This on-demand check reads what the provider relies on:

    python -m tools.rws_contract_check

* the catalogue (`OphalenCatalogus`): the three lists, water level (`WATHTE`, cm)
  and discharge (`Q`, m³/s) with hundreds of locations, positions near the
  Netherlands, and a name for each,
* the latest values (`OphalenLaatsteWaarnemingen`) of every water level and
  discharge location: the shape of a group (location, datum, list of readings),
  and that enough locations deliver a current value,
* the reference stations Lobith (Rhine: level and discharge) and Yerseke (tidal):
  datum, unit, plausible values, a value of the last hours,
* a series (`OphalenWaarnemingen`): a day of Lobith at 10-minute steps,
* the way a refused request is answered (HTTP 400 with the reason).

Exit code 0: everything is as expected. Exit code 1: drift was found (every
problem is listed). Five requests, about 6 MB (the latest values of all gauges).
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from aiohttp import ClientSession

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.rws.api import RwsClient, RwsError
from custom_components.hydro_monitor.providers.rws.mapper import (
    code_of,
    datum_of,
    delivers_now,
    locations_by_type,
    pick_group,
    points_of,
)

LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE

LOBITH = "lobith.bovenrijn.tolkamer"
YERSEKE = "yerseke"

# Seen on 2026-12-13: 706 locations with a level and 199 with a discharge (m³/s),
# of which about 311 and 110 delivered in the last 24 hours.
MINIMUM_LOCATIONS = {LEVEL: 500, DISCHARGE: 150}
MINIMUM_DELIVERING = {LEVEL: 150, DISCHARGE: 60}
# The Netherlands and the border waters (Meuse in Belgium, Rhine at the border).
_BOUNDS = (2.0, 8.0, 49.0, 55.0)  # west, east, south, north

_GROUP_KEYS = ("Locatie", "AquoMetadata", "MetingenLijst")
_RECENT = timedelta(hours=3)
# Plausible, with the datum: Lobith reaches 600-1700 cm NAP.
_LEVEL_RANGE = (-500.0, 2000.0)


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def check_catalog(catalog: Any) -> list[str]:
    """Return the problems with the catalogue."""
    if not isinstance(catalog, dict) or not all(
        isinstance(catalog.get(key), list)
        for key in ("LocatieLijst", "AquoMetadataLijst", "AquoMetadataLocatieLijst")
    ):
        return ["catalogue: the three lists are missing"]

    problems: set[str] = set()
    west, east, south, north = _BOUNDS

    if any(
        not (isinstance(location.get("Code"), str) and location["Code"])
        for location in catalog["LocatieLijst"]
    ):
        problems.add("catalogue: a location without a code")

    for location in catalog["LocatieLijst"]:
        if "Naam" not in location or "Locatie_MessageID" not in location:
            problems.add("catalogue: a location has no name or message id")
            break

    found = locations_by_type(catalog)

    for measurement_type, minimum in MINIMUM_LOCATIONS.items():
        count = len(found[measurement_type])

        if count < minimum:
            problems.add(
                f"catalogue: only {count} {measurement_type.value} locations "
                f"(expected at least {minimum}; did the quantity or unit change?)"
            )

    positioned = [
        location
        for locations in found.values()
        for location in locations.values()
        if _is_number(location.get("Lat")) and _is_number(location.get("Lon"))
    ]
    inside = [
        location
        for location in positioned
        if west <= location["Lon"] <= east and south <= location["Lat"] <= north
    ]

    if positioned and len(inside) < 0.9 * len(positioned):
        problems.add("catalogue: many positions are outside the Netherlands (swapped Lat/Lon?)")

    return sorted(problems)


def check_latest_shape(groups: Any, label: str) -> list[str]:
    """Return the problems with the shape of the groups of an answer."""
    if not isinstance(groups, list) or not groups:
        return [f"{label}: no groups of observations"]

    problems: set[str] = set()

    for group in groups:
        missing = [key for key in _GROUP_KEYS if key not in group]

        if missing:
            problems.add(f"{label}: a group lacks {sorted(missing)}")
            continue

        for item in group["MetingenLijst"][:1]:
            if not (
                isinstance(item, dict)
                and isinstance(item.get("Tijdstip"), str)
                and isinstance(item.get("Meetwaarde"), dict)
                and "Waarde_Numeriek" in item["Meetwaarde"]
            ):
                problems.add(f"{label}: a reading has no Tijdstip / Meetwaarde.Waarde_Numeriek")

    return sorted(problems)


def check_delivering(
    measurement_type: HydroMeasurementType,
    groups: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[str]:
    """Return the problems with how many locations deliver a current value."""
    now = now or datetime.now(UTC)
    by_code: dict[str, list[dict[str, Any]]] = {}

    for group in groups:
        code = code_of(group)

        if code:
            by_code.setdefault(code, []).append(group)

    delivering = sum(
        1
        for grouped in by_code.values()
        if delivers_now(grouped, measurement_type, now=now) is not None
    )

    if delivering < MINIMUM_DELIVERING[measurement_type]:
        return [
            f"latest values: only {delivering} {measurement_type.value} locations deliver a "
            f"value of the last day (expected at least {MINIMUM_DELIVERING[measurement_type]})"
        ]

    return []


def check_reference(
    groups: list[dict[str, Any]],
    measurement_type: HydroMeasurementType,
    label: str,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Return the problems with a reference location's current group."""
    now = now or datetime.now(UTC)
    group = pick_group(groups, measurement_type, now=now)

    if group is None:
        return [f"{label}: no usable group for the {measurement_type.value}"]

    points = points_of(group, measurement_type)
    problems: list[str] = []
    metadata = group["AquoMetadata"]

    if measurement_type is LEVEL:
        if datum_of(group) not in {"NAP", "MSL", "TAW"}:
            problems.append(f"{label}: datum {datum_of(group)!r} is not NAP, MSL or TAW")

        if (metadata.get("Eenheid") or {}).get("Code") != "cm":
            problems.append(f"{label}: unit {(metadata.get('Eenheid') or {}).get('Code')!r}, expected 'cm'")

        low, high = _LEVEL_RANGE

        if not low <= points[-1][1] <= high:
            problems.append(f"{label}: level {points[-1][1]} cm outside the plausible {low}-{high}")
    elif (metadata.get("Eenheid") or {}).get("Code") != "m3/s":
        problems.append(f"{label}: unit {(metadata.get('Eenheid') or {}).get('Code')!r}, expected 'm3/s'")

    if now - points[-1][0] > _RECENT:
        problems.append(f"{label}: the newest value is from {points[-1][0]:%Y-%m-%d %H:%M} UTC")

    return problems


def check_series(groups: Any, *, now: datetime | None = None) -> list[str]:
    """Return the problems with a day of the reference station's level."""
    now = now or datetime.now(UTC)
    group = pick_group(groups, LEVEL, now=now) if isinstance(groups, list) else None

    if group is None:
        return ["series: no usable group for the reference station"]

    points = points_of(group, LEVEL)

    if len(points) < 100:
        return [f"series: only {len(points)} readings in a day (expected about 144)"]

    steps = sorted(
        (later[0] - earlier[0]).total_seconds() for earlier, later in zip(points, points[1:])
    )
    median = steps[len(steps) // 2]

    if median != 600:
        return [f"series: the step is {median:.0f} s, expected 600 (10 minutes)"]

    return []


async def _check_live() -> list[str]:
    """Run every check against the live service."""
    problems: list[str] = []

    async with ClientSession() as session:
        client = RwsClient(session)

        try:
            catalog = await client.async_get_catalog()
        except RwsError as err:
            return [f"catalogue request failed: {err}"]

        problems.extend(check_catalog(catalog))
        found = locations_by_type(catalog)

        for measurement_type in (LEVEL, DISCHARGE):
            label = f"latest {measurement_type.value}"

            try:
                groups = await client.async_get_latest(
                    list(found[measurement_type]), [measurement_type]
                )
            except RwsError as err:
                problems.append(f"{label} request failed: {err}")
                continue

            shape = check_latest_shape(groups, label)
            problems.extend(shape)

            if not shape:
                problems.extend(check_delivering(measurement_type, groups))

        for code, measurement_type in (
            (LOBITH, LEVEL),
            (LOBITH, DISCHARGE),
            (YERSEKE, LEVEL),
        ):
            label = f"{code} {measurement_type.value}"

            try:
                groups = await client.async_get_latest([code], [measurement_type])
            except RwsError as err:
                problems.append(f"{label} request failed: {err}")
                continue

            problems.extend(check_reference(groups, measurement_type, label))

        try:
            now = datetime.now(UTC)
            problems.extend(
                check_series(
                    await client.async_get_series(LOBITH, LEVEL, now - timedelta(days=1), now)
                )
            )
        except RwsError as err:
            problems.append(f"series request failed: {err}")

        try:
            await client.async_get_latest(["nonexistent.station"], [LEVEL])
            problems.append("a request for an unknown location was not refused any more")
        except RwsError as err:
            if "nonexistent.station" not in str(err):
                problems.append(f"an unknown location is refused without naming it: {err}")

    return problems


def main() -> int:
    """Run the check and print a report; return the process exit code."""
    problems = asyncio.run(_check_live())

    if not problems:
        print(
            "OK: the Rijkswaterstaat catalogue, latest values, the reference stations "
            "and the series match what Hydro Monitor expects."
        )
        return 0

    print(f"Rijkswaterstaat API drift detected ({len(problems)} problem(s)):")
    for problem in problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
