"""Check that the live eHYD (Austria) service still looks the way Hydro Monitor expects.

The OGC API of the BMLUK is an open dataset, but it promises no version and no
stability, and units and field names are data, not schema. This on-demand check
reads the two collections the provider uses and verifies what it relies on:

    python -m tools.ehyd_contract_check

* `pegel_aktuell`: the fields, the units (Q in m³/s, W in cm or m ü.A), plausible
  magnitudes, positions in Austria, timestamps with an offset, and that most
  gauges have a recent value,
* `grundwasser_aktuell`: the fields, a date as time, levels in metres above sea
  level, `transp` as a flag, and that most stations have a recent value,
* the station filter (`filter=hzbnr=...`, CQL2) that every update uses, with the
  reference stations Bangs (discharge) and Achau (groundwater),
* the website's own diagram endpoints (undocumented, `services/Diagram/...`) that
  give a new entry its history: a gauge's 7 days and its thresholds (Bangs), a
  groundwater station's 30 days and its statistics per calendar day (Lorüns, which
  has measured since 1996).

Exit code 0: everything is as expected. Exit code 1: drift was found (every
problem is listed). Seven small requests, about 100 KB in all.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from aiohttp import ClientSession

from custom_components.hydro_monitor.providers.ehyd.api import EhydClient, EhydError
from custom_components.hydro_monitor.providers.ehyd.const import (
    COLLECTION_GROUNDWATER,
    COLLECTION_SURFACE,
    DIAGRAM_GROUNDWATER,
    DIAGRAM_GROUNDWATER_LONGTERM,
    DIAGRAM_SURFACE,
    THRESHOLD_NONE,
)
from custom_components.hydro_monitor.providers.ehyd.mapper import (
    points_from_groundwater_diagram,
    points_from_surface_diagram,
)
from custom_components.hydro_monitor.providers.series import parse_timestamp

REFERENCE_SURFACE = "200014"  # Bangs, the Rhine (discharge)
REFERENCE_GROUNDWATER = "300012"  # Achau (groundwater)
# For the diagram endpoints: Bangs again, and Lorüns (Vorarlberg), a groundwater
# station with statistics since 1996.
REFERENCE_DIAGRAM_GROUNDWATER = "347179"

_SURFACE_KEYS = (
    "hzbnr",
    "messstelle",
    "wert",
    "einheit",
    "zeitpunkt",
    "parameter",
    "gewaesser",
    "hydrodienst",
)
_GROUNDWATER_KEYS = ("hzbnr", "messstelle", "wert", "zeitpunkt", "bundesland", "transp")

# Seen on 2026-12-10: Q in m³/s (an empty unit when there is no value), W in cm
# or, for lakes, in m ü.A.
_UNITS = {"Q": {"m³/s", ""}, "W": {"cm", "m ü.A"}}
_PARAMETERS = frozenset(_UNITS)
# Plausible values per unit: wide, but a change of unit lands far outside.
_RANGE = {"m³/s": (0.0, 20000.0), "cm": (-100.0, 2500.0), "m ü.A": (100.0, 2500.0)}
_GROUNDWATER_RANGE = (100.0, 3000.0)  # metres above sea level (seen 113-1545)
# Austria with a margin: longitude 9-17.5, latitude 46-49.5.
_BOUNDS = (9.0, 17.5, 46.0, 49.5)

MINIMUM_SURFACE = 200
MINIMUM_GROUNDWATER = 150
# Share of stations with a recent value below which the service looks stalled.
MINIMUM_FRESH_SHARE = 0.6


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _position_problem(row: dict[str, Any]) -> str | None:
    coordinates = (row.get("geometry") or {}).get("coordinates")

    if not (isinstance(coordinates, list) and len(coordinates) >= 2):
        return "no position"

    longitude, latitude = coordinates[0], coordinates[1]
    west, east, south, north = _BOUNDS

    if not (_is_number(longitude) and _is_number(latitude)):
        return "non-numeric position"

    if not (west <= longitude <= east and south <= latitude <= north):
        return f"position outside Austria: {longitude}, {latitude}"

    return None


def check_surface(rows: Any, *, now: datetime | None = None) -> list[str]:
    """Return the problems with the rows of `pegel_aktuell`."""
    if not isinstance(rows, list) or len(rows) < MINIMUM_SURFACE:
        count = len(rows) if isinstance(rows, list) else "no"
        return [f"gauges: expected at least {MINIMUM_SURFACE} rows, got {count}"]

    now = now or datetime.now(UTC)
    problems: set[str] = set()
    fresh = 0

    for row in rows:
        properties = row.get("properties") if isinstance(row, dict) else None

        if not isinstance(properties, dict):
            problems.add("gauges: a row has no properties")
            continue

        missing = [key for key in _SURFACE_KEYS if key not in properties]

        if missing:
            problems.add(f"gauges: missing key(s) {sorted(missing)}")
            continue

        if not isinstance(properties["hzbnr"], int) or isinstance(properties["hzbnr"], bool):
            problems.add("gauges: hzbnr is not an integer any more")

        position = _position_problem(row)

        if position:
            problems.add(f"gauges: {position}")

        parameter, unit, value = (
            properties["parameter"],
            properties["einheit"],
            properties["wert"],
        )

        if parameter not in _PARAMETERS:
            problems.add(f"gauges: unexpected parameter {parameter!r}")
            continue

        if unit not in _UNITS[parameter]:
            problems.add(f"gauges: unexpected unit {unit!r} for {parameter}")

        if value is None:
            continue

        if not _is_number(value):
            problems.add(f"gauges: non-numeric value {value!r}")
            continue

        low, high = _RANGE.get(unit, (float("-inf"), float("inf")))

        if not low <= value <= high:
            problems.add(
                f"gauges: {value} {unit} outside the plausible {low}-{high} "
                "(did the unit change?)"
            )

        moment = parse_timestamp(properties["zeitpunkt"])

        if moment is None or "T" not in str(properties["zeitpunkt"]):
            problems.add(f"gauges: unreadable timestamp {properties['zeitpunkt']!r}")
        elif now - moment <= timedelta(hours=24):
            fresh += 1

    if fresh < MINIMUM_FRESH_SHARE * len(rows):
        problems.add(
            f"gauges: only {fresh} of {len(rows)} have a value of the last day "
            "(is the service stalled?)"
        )

    return sorted(problems)


def check_groundwater(rows: Any, *, now: datetime | None = None) -> list[str]:
    """Return the problems with the rows of `grundwasser_aktuell`."""
    if not isinstance(rows, list) or len(rows) < MINIMUM_GROUNDWATER:
        count = len(rows) if isinstance(rows, list) else "no"
        return [f"groundwater: expected at least {MINIMUM_GROUNDWATER} rows, got {count}"]

    now = now or datetime.now(UTC)
    problems: set[str] = set()
    fresh = 0
    low, high = _GROUNDWATER_RANGE

    for row in rows:
        properties = row.get("properties") if isinstance(row, dict) else None

        if not isinstance(properties, dict):
            problems.add("groundwater: a row has no properties")
            continue

        missing = [key for key in _GROUNDWATER_KEYS if key not in properties]

        if missing:
            problems.add(f"groundwater: missing key(s) {sorted(missing)}")
            continue

        position = _position_problem(row)

        if position:
            problems.add(f"groundwater: {position}")

        if not isinstance(properties["transp"], bool):
            problems.add(f"groundwater: transp is {properties['transp']!r}, not a flag")

        value = properties["wert"]

        if value is None:
            continue

        if not _is_number(value):
            problems.add(f"groundwater: non-numeric value {value!r}")
        elif not low <= value <= high:
            problems.add(
                f"groundwater: {value} outside the plausible {low}-{high} m ü.A "
                "(did the unit change?)"
            )

        moment = parse_timestamp(properties["zeitpunkt"])

        if moment is None:
            problems.add(f"groundwater: unreadable date {properties['zeitpunkt']!r}")
        elif now - moment <= timedelta(days=7) and not properties["transp"]:
            fresh += 1

    if fresh < MINIMUM_FRESH_SHARE * len(rows):
        problems.add(
            f"groundwater: only {fresh} of {len(rows)} have a value of the last week "
            "(is the service stalled?)"
        )

    return sorted(problems)


def check_filter(label: str, rows: Any, hzbnr: str) -> list[str]:
    """Return the problems with the answer to the one-station filter."""
    if not isinstance(rows, list) or len(rows) != 1:
        count = len(rows) if isinstance(rows, list) else "no"
        return [f"{label}: the station filter returned {count} rows instead of 1"]

    properties = (rows[0] or {}).get("properties") or {}

    if str(properties.get("hzbnr")) != hzbnr:
        return [f"{label}: the filter returned station {properties.get('hzbnr')!r}, not {hzbnr}"]

    return []


_THRESHOLD_KEYS = (
    "niedrigwasser",
    "mittelwasser",
    "erhmittelwasser",
    "hochwasser1",
    "hochwasser2",
    "hochwasser3",
)
_LONGTERM_SERIES = ("min_data", "p5_data", "mit_data", "p95_data", "max_data", "max_year")
# 365 days of a year without 29 February.
_LONGTERM_DAYS = 365


def check_surface_diagram(data: Any, *, now: datetime | None = None) -> list[str]:
    """Return the problems with a gauge's `pegelBgis` answer (7 days, thresholds)."""
    if not isinstance(data, dict):
        return ["gauge diagram: no answer for the reference gauge"]

    now = now or datetime.now(UTC)
    problems: list[str] = []
    missing = [
        key
        for key in ("categories", "data", "einheit", "parameter", *_THRESHOLD_KEYS)
        if key not in data
    ]

    if missing:
        return [f"gauge diagram: missing key(s) {sorted(missing)}"]

    if not (
        isinstance(data["categories"], list)
        and isinstance(data["data"], list)
        and len(data["categories"]) == len(data["data"])
        and len(data["data"]) >= 100
    ):
        return ["gauge diagram: no list of at least 100 matching times and values"]

    points = points_from_surface_diagram(data)

    if len(points) < 0.9 * len(data["data"]):
        problems.append("gauge diagram: times or values cannot be read any more")
    elif now - points[-1][0] > timedelta(hours=24):
        problems.append(f"gauge diagram: the newest point is from {points[-1][0]:%Y-%m-%d %H:%M} UTC")

    if data["einheit"] != "m³/s":
        problems.append(f"gauge diagram: unit {data['einheit']!r}, expected 'm³/s'")

    for key in _THRESHOLD_KEYS:
        try:
            float(data[key])
        except (TypeError, ValueError):
            problems.append(f"gauge diagram: threshold {key} is {data[key]!r}, not a number")

    if all(str(data[key]) != str(THRESHOLD_NONE) for key in _THRESHOLD_KEYS):
        problems.append(
            f"gauge diagram: no threshold says {THRESHOLD_NONE} (no mark) any more: "
            "has the marker for a missing mark changed?"
        )

    return problems


def check_groundwater_diagram(data: Any, *, now: datetime | None = None) -> list[str]:
    """Return the problems with a station's `grundwasserBgis` answer (30 days)."""
    if not isinstance(data, dict) or not isinstance(data.get("points_in_time"), list):
        return ["groundwater diagram: no list of days for the reference station"]

    now = now or datetime.now(UTC)
    points = points_from_groundwater_diagram(data)
    low, high = _GROUNDWATER_RANGE
    problems: list[str] = []

    if len(points) < 20:
        return [f"groundwater diagram: only {len(points)} readable days of about 30"]

    if now - points[-1][0] > timedelta(days=7):
        problems.append(f"groundwater diagram: the newest day is {points[-1][0]:%Y-%m-%d}")

    if not all(low <= value <= high for _day, value in points):
        problems.append(
            f"groundwater diagram: values outside the plausible {low}-{high} m ü.A "
            "(did the unit change?)"
        )

    return problems


def check_longterm(data: Any) -> list[str]:
    """Return the problems with a station's `grundwasserLongtermBgis` answer."""
    if not isinstance(data, dict):
        return ["groundwater statistics: no answer for the reference station"]

    missing = [
        key
        for key in (*_LONGTERM_SERIES, "points_in_time_historisch", "data_from", "data_till")
        if key not in data
    ]

    if missing:
        return [f"groundwater statistics: missing key(s) {sorted(missing)}"]

    problems: list[str] = []
    days = data["points_in_time_historisch"]

    if not (isinstance(days, list) and len(days) == _LONGTERM_DAYS):
        problems.append(f"groundwater statistics: expected {_LONGTERM_DAYS} calendar days")

    for name in _LONGTERM_SERIES:
        if not isinstance(data[name], list) or len(data[name]) != _LONGTERM_DAYS:
            problems.append(f"groundwater statistics: {name} is not a list of {_LONGTERM_DAYS}")

    if problems:
        return problems

    if not all(isinstance(data[key], int) for key in ("data_from", "data_till")):
        problems.append("groundwater statistics: data_from / data_till are not years")

    if not all(
        all(_is_number(data[name][index]) for name in _LONGTERM_SERIES)
        for index in range(_LONGTERM_DAYS)
    ):
        problems.append("groundwater statistics: the reference station has gaps in them")
    elif not all(
        data["min_data"][i] <= data["p5_data"][i] <= data["mit_data"][i]
        <= data["p95_data"][i] <= data["max_data"][i]
        for i in range(_LONGTERM_DAYS)
    ):
        problems.append("groundwater statistics: minimum, 5 %, mean, 95 %, maximum not in order")

    return problems


async def _check_live() -> list[str]:
    """Run every check against the live service."""
    problems: list[str] = []

    async with ClientSession() as session:
        client = EhydClient(session)

        for collection, check, label in (
            (COLLECTION_SURFACE, check_surface, "gauges"),
            (COLLECTION_GROUNDWATER, check_groundwater, "groundwater"),
        ):
            try:
                problems.extend(check(await client.async_get_stations(collection)))
            except EhydError as err:
                problems.append(f"{label} request failed: {err}")

        for collection, hzbnr, label in (
            (COLLECTION_SURFACE, REFERENCE_SURFACE, f"filter {REFERENCE_SURFACE}"),
            (COLLECTION_GROUNDWATER, REFERENCE_GROUNDWATER, f"filter {REFERENCE_GROUNDWATER}"),
        ):
            try:
                problems.extend(
                    check_filter(label, await client.async_get_filtered(collection, hzbnr), hzbnr)
                )
            except EhydError as err:
                problems.append(f"{label} request failed: {err}")

        for kind, hzbnr, check, label in (
            (DIAGRAM_SURFACE, REFERENCE_SURFACE, check_surface_diagram, "gauge diagram"),
            (
                DIAGRAM_GROUNDWATER,
                REFERENCE_DIAGRAM_GROUNDWATER,
                check_groundwater_diagram,
                "groundwater diagram",
            ),
            (
                DIAGRAM_GROUNDWATER_LONGTERM,
                REFERENCE_DIAGRAM_GROUNDWATER,
                check_longterm,
                "groundwater statistics",
            ),
        ):
            try:
                problems.extend(check(await client.async_get_diagram(kind, hzbnr)))
            except EhydError as err:
                problems.append(f"{label} request failed: {err}")

    return problems


def main() -> int:
    """Run the check and print a report; return the process exit code."""
    problems = asyncio.run(_check_live())

    if not problems:
        print(
            "OK: the eHYD gauges, groundwater stations, units, the station filter and "
            "the diagram endpoints match what Hydro Monitor expects."
        )
        return 0

    print(f"eHYD API drift detected ({len(problems)} problem(s)):")
    for problem in problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
