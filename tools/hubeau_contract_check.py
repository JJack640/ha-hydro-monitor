"""Check that the live Hub'Eau APIs still look the way Hydro Monitor expects.

Hub'Eau is a platform of versioned REST APIs, but units, field names and the
way "real time" is delivered are data, not schema. This on-demand check reads
a few small samples around Strasbourg (the Rhine at Kehl, a handful of
groundwater stations) and verifies what the provider relies on:

    python -m tools.hubeau_contract_check

* hydrometry v2: the station list and its fields, the capability probe
  (which stations reported lately), the newest observation of the Rhine at
  Kehl (the API does not name its units, so the magnitudes are checked: water
  level in mm, discharge in l/s), the 27-day hourly history,
* the newest hours at the stations' own pace (the value and the 1-hour trend),
* the daily history of 30 years (`obs_elab`) and the vocabulary of its status and
  qualification codes, which the station history filters on,
* Vigicrues, the undocumented JSON service the provider falls back on when
  Hub'Eau does not answer (series shape, ordering, magnitude),
* piezometry v1: the real-time stations of an area, their details and the
  hourly series of one of them.

Exit code 0: everything is as expected. Exit code 1: drift was found (every
problem is listed). About ten read-only requests, a few KB each. Hub'Eau lets
about one request in eight hang; the client already retries once.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from typing import Any

from aiohttp import ClientSession

from custom_components.hydro_monitor.providers.hubeau.api import (
    HubeauClient,
    HubeauError,
)
from custom_components.hydro_monitor.providers.hubeau.catalog import _bbox

STRASBOURG = (48.58, 7.75)
HYDRO_RADIUS_KM = 25
GROUNDWATER_RADIUS_KM = 100
# The Rhine at Kehl: water level every 15 minutes, discharge now and then.
REFERENCE_STATION = "A060005050"
# A groundwater station with a real-time series (checked 2026-11); another one
# of the area is used when it is not delivering.
REFERENCE_GROUNDWATER_STATION = "01673X0009/F"

_REQUIRED_STATION_KEYS = (
    "code_station",
    "libelle_station",
    "latitude_station",
    "longitude_station",
)
_REQUIRED_GROUNDWATER_KEYS = ("code_bss", "libelle_pe", "x", "y")

# Plausible readings of the Rhine at Kehl, in the units Hub'Eau delivers (mm
# and l/s). Seen in 2026: 2000-4000 mm and 500 000-2 500 000 l/s; the bands are
# wide, but a switch to cm or m³/s lands far outside them.
_KEHL_LEVEL_MM = (500, 9000)
_KEHL_DISCHARGE_LS = (100_000, 6_000_000)
# The Rhine at Strasbourg, whose daily history is long (since 2013) and which
# Vigicrues serves too.
HISTORY_STATION = "A061005051"
# Daily maxima of its water level, in mm (seen: 930-3300).
_STRASBOURG_DAILY_LEVEL_MM = (300, 9000)
# Sandre nomenclatures: status 510 (0 none, 4 raw, 8 corrected, 12 pre-validated,
# 16 validated), qualification 508 (0 unknown, 12 doubtful, 16 not qualified,
# 20 good). The station history keeps statuses 12 and 16 and drops qualification
# 12; a new code would change what it keeps without anyone noticing.
KNOWN_STATUSES = frozenset({0, 4, 8, 12, 16})
KNOWN_QUALIFICATIONS = frozenset({0, 12, 16, 20})
MINIMUM_RECENT_ROWS = 4  # the 1-hour trend needs four points
# Vigicrues' water level of the Rhine at Strasbourg after conversion to mm.
_VIGICRUES_LEVEL_MM = (200, 12000)

# Groundwater levels are metres above sea level in France.
_GROUNDWATER_LEVEL_M = (-50.0, 4800.0)

MINIMUM_HISTORY_POINTS = 100


def _timestamp_problem(label: str, value: Any) -> str | None:
    """Return a problem when a value is not a timestamp with a time zone."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return f"{label}: unreadable timestamp {value!r}"

    if parsed.tzinfo is None:
        return f"{label}: timestamp without an offset: {value!r}"

    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def check_stations(stations: Any, *, minimum: int = 5) -> list[str]:
    """Return the problems with the hydrometry station list of an area."""
    if not isinstance(stations, list) or len(stations) < minimum:
        return [f"stations: expected a list of at least {minimum} stations"]

    problems: list[str] = []
    missing: set[str] = set()
    bad_position = 0

    for station in stations:
        if not isinstance(station, dict):
            problems.append(f"stations: entry is not an object: {station!r}")
            continue

        missing.update(k for k in _REQUIRED_STATION_KEYS if k not in station)

        if not (
            _is_number(station.get("latitude_station"))
            and _is_number(station.get("longitude_station"))
        ):
            bad_position += 1

    if missing:
        problems.append(f"stations: missing key(s) {sorted(missing)}")
    if bad_position:
        problems.append(f"stations: {bad_position} without a numeric position")
    if not any(
        isinstance(s, dict) and s.get("code_station") == REFERENCE_STATION
        for s in stations
    ):
        problems.append(f"stations: reference station {REFERENCE_STATION} is missing")

    return problems


def check_probe(label: str, active: Any, *, must_contain: str | None = None) -> list[str]:
    """Return the problems with the "which stations reported lately" answer."""
    if not isinstance(active, set) or not active:
        return [f"{label}: no station reported in the last hours"]

    if must_contain is not None and must_contain not in active:
        return [f"{label}: {must_contain} did not report in the last hours"]

    return []


def check_observation(
    label: str, row: Any, *, minimum: float, maximum: float
) -> list[str]:
    """Return the problems with the newest observation of the reference gauge.

    `minimum`/`maximum` bound the plausible value in the unit Hub'Eau delivers;
    the API names no unit, so this is what notices a change of unit.
    """
    if not isinstance(row, dict):
        return [f"{label}: no observation"]

    problems: list[str] = []
    problem = _timestamp_problem(label, row.get("date_obs"))

    if problem:
        problems.append(problem)

    value = row.get("resultat_obs")

    if not _is_number(value):
        problems.append(f"{label}: non-numeric value {value!r}")
    elif not minimum <= value <= maximum:
        problems.append(
            f"{label}: value {value} outside the plausible {minimum}-{maximum} "
            "(did the unit change?)"
        )

    return problems


def check_history(label: str, rows: Any) -> list[str]:
    """Return the problems with the hourly history."""
    if not isinstance(rows, list) or len(rows) < MINIMUM_HISTORY_POINTS:
        count = len(rows) if isinstance(rows, list) else "no"
        return [
            f"{label}: expected at least {MINIMUM_HISTORY_POINTS} hourly points, "
            f"got {count}"
        ]

    for row in rows:
        if not isinstance(row, dict):
            return [f"{label}: history entry is not an object: {row!r}"]

        problem = _timestamp_problem(label, row.get("date_obs"))

        if problem:
            return [problem]

        if not _is_number(row.get("resultat_obs")):
            return [f"{label}: non-numeric value {row.get('resultat_obs')!r}"]

    return []


def check_recent(label: str, rows: Any) -> list[str]:
    """Return the problems with the newest hours of a gauge (newest first)."""
    if not isinstance(rows, list) or len(rows) < MINIMUM_RECENT_ROWS:
        count = len(rows) if isinstance(rows, list) else "no"
        return [
            f"{label}: expected at least {MINIMUM_RECENT_ROWS} rows from the last "
            f"hours, got {count}"
        ]

    stamps: list[str] = []

    for row in rows:
        if not isinstance(row, dict):
            return [f"{label}: row is not an object: {row!r}"]

        problem = _timestamp_problem(label, row.get("date_obs"))

        if problem:
            return [problem]

        if not _is_number(row.get("resultat_obs")):
            return [f"{label}: non-numeric value {row.get('resultat_obs')!r}"]

        stamps.append(row["date_obs"])

    if stamps != sorted(stamps, reverse=True):
        return [f"{label}: rows are not newest first"]

    return []


def check_daily_history(
    label: str, rows: Any, *, minimum_days: int, bounds: tuple[float, float]
) -> list[str]:
    """Return the problems with the daily values (`obs_elab`) of a station."""
    if not isinstance(rows, list) or len(rows) < minimum_days:
        count = len(rows) if isinstance(rows, list) else "no"
        return [f"{label}: expected at least {minimum_days} daily values, got {count}"]

    problems: list[str] = []
    statuses: set[Any] = set()
    qualifications: set[Any] = set()
    without_codes = 0
    low, high = bounds

    for row in rows:
        if not isinstance(row, dict):
            return [f"{label}: row is not an object: {row!r}"]

        try:
            datetime.fromisoformat(str(row.get("date_obs_elab")))
        except ValueError:
            return [f"{label}: unreadable date {row.get('date_obs_elab')!r}"]

        value = row.get("resultat_obs_elab")

        if value is not None and not _is_number(value):
            return [f"{label}: non-numeric value {value!r}"]

        if _is_number(value) and not low <= value <= high:
            return [
                f"{label}: value {value} outside the plausible {low}-{high} "
                "(did the unit change?)"
            ]

        if "code_statut" not in row or "code_qualification" not in row:
            without_codes += 1

        statuses.add(row.get("code_statut"))
        qualifications.add(row.get("code_qualification"))

    if without_codes > len(rows) // 2:
        problems.append(
            f"{label}: code_statut / code_qualification missing in {without_codes} "
            "rows (the station history filters on them)"
        )

    unknown_statuses = statuses - KNOWN_STATUSES - {None}
    unknown_qualifications = qualifications - KNOWN_QUALIFICATIONS - {None}

    if unknown_statuses:
        problems.append(f"{label}: unknown status code(s) {sorted(unknown_statuses)}")
    if unknown_qualifications:
        problems.append(
            f"{label}: unknown qualification code(s) {sorted(unknown_qualifications)}"
        )

    return problems


def check_vigicrues(label: str, rows: Any) -> list[str]:
    """Return the problems with Vigicrues' rows (the fallback; as the client maps them)."""
    problems = check_recent(label, rows)

    if problems:
        return problems

    low, high = _VIGICRUES_LEVEL_MM
    newest = rows[0]["resultat_obs"]

    if not low <= newest <= high:
        return [
            f"{label}: value {newest} mm outside the plausible {low}-{high} "
            "(did the unit change?)"
        ]

    return []


def check_groundwater_stations(stations: Any) -> list[str]:
    """Return the problems with the details of groundwater stations."""
    if not isinstance(stations, list) or not stations:
        return ["groundwater stations: expected a non-empty list"]

    problems: list[str] = []
    missing: set[str] = set()
    bad_altitude = 0

    for station in stations:
        if not isinstance(station, dict):
            problems.append(f"groundwater stations: entry is not an object: {station!r}")
            continue

        missing.update(k for k in _REQUIRED_GROUNDWATER_KEYS if k not in station)

        # The list writes the altitude as text, the series as a number.
        try:
            float(station.get("altitude_station"))
        except (TypeError, ValueError):
            bad_altitude += 1

        if "/" not in str(station.get("code_bss", "")):
            problems.append(
                f"groundwater stations: code without a slash: {station.get('code_bss')!r}"
                " (the provider tells groundwater ids by the slash)"
            )

    if missing:
        problems.append(f"groundwater stations: missing key(s) {sorted(missing)}")
    # A few stations have no altitude; most must have one (depth below ground).
    if bad_altitude > len(stations) // 2:
        problems.append(
            f"groundwater stations: {bad_altitude} of {len(stations)} without "
            "an altitude"
        )

    return problems


def check_groundwater_series(label: str, rows: Any) -> list[str]:
    """Return the problems with the hourly series of a groundwater station."""
    if not isinstance(rows, list) or len(rows) < MINIMUM_HISTORY_POINTS:
        count = len(rows) if isinstance(rows, list) else "no"
        return [
            f"{label}: expected at least {MINIMUM_HISTORY_POINTS} hourly rows, "
            f"got {count}"
        ]

    low, high = _GROUNDWATER_LEVEL_M

    for row in rows:
        if not isinstance(row, dict):
            return [f"{label}: row is not an object: {row!r}"]

        problem = _timestamp_problem(label, row.get("date_mesure"))

        if problem:
            return [problem]

        level = row.get("niveau_eau_ngf")

        if not _is_number(level):
            return [f"{label}: non-numeric level {level!r}"]

        if not low <= level <= high:
            return [f"{label}: level {level} outside {low}-{high} m (did the unit change?)"]

    return []


async def _check_live() -> list[str]:
    """Run every check against the live Hub'Eau APIs."""
    problems: list[str] = []
    latitude, longitude = STRASBOURG

    async with ClientSession() as session:
        client = HubeauClient(session)

        # --- hydrometry ---------------------------------------------------------
        try:
            stations = await client.async_get_stations_in_radius(
                latitude, longitude, HYDRO_RADIUS_KM
            )
        except HubeauError as err:
            problems.append(f"hydrometry station list request failed: {err}")
        else:
            problems.extend(check_stations(stations))

        for grandeur, must_contain in (("H", REFERENCE_STATION), ("Q", None)):
            try:
                active = await client.async_get_active_stations_in_radius(
                    latitude, longitude, HYDRO_RADIUS_KM, grandeur
                )
            except HubeauError as err:
                problems.append(f"{grandeur} probe request failed: {err}")
            else:
                problems.extend(
                    check_probe(f"{grandeur} probe", active, must_contain=must_contain)
                )

        for grandeur, bounds in (("H", _KEHL_LEVEL_MM), ("Q", _KEHL_DISCHARGE_LS)):
            label = f"{REFERENCE_STATION}/{grandeur}"

            try:
                problems.extend(
                    check_observation(
                        label,
                        await client.async_get_latest(REFERENCE_STATION, grandeur),
                        minimum=bounds[0],
                        maximum=bounds[1],
                    )
                )
            except HubeauError as err:
                problems.append(f"{label} latest request failed: {err}")

        try:
            problems.extend(
                check_history(
                    f"{REFERENCE_STATION}/H history",
                    await client.async_get_history(REFERENCE_STATION, "H"),
                )
            )
        except HubeauError as err:
            problems.append(f"{REFERENCE_STATION}/H history request failed: {err}")

        # --- the newest hours, the history and the fallback ---------------------
        label = f"{REFERENCE_STATION}/H recent"

        try:
            problems.extend(
                check_recent(
                    label, await client.async_get_recent(REFERENCE_STATION, "H")
                )
            )
        except HubeauError as err:
            problems.append(f"{label} request failed: {err}")

        label = f"{HISTORY_STATION}/HIXnJ daily history"

        try:
            problems.extend(
                check_daily_history(
                    label,
                    await client.async_get_daily_series(HISTORY_STATION, "HIXnJ"),
                    minimum_days=1095,
                    bounds=_STRASBOURG_DAILY_LEVEL_MM,
                )
            )
        except HubeauError as err:
            problems.append(f"{label} request failed: {err}")

        label = f"Vigicrues {HISTORY_STATION}/H"

        try:
            problems.extend(
                check_vigicrues(
                    label, await client.async_get_vigicrues_recent(HISTORY_STATION, "H")
                )
            )
        except HubeauError as err:
            problems.append(f"{label}: fallback service failed: {err}")

        # --- groundwater --------------------------------------------------------
        try:
            active_groundwater = await client.async_get_active_groundwater_stations(
                _bbox(latitude, longitude, GROUNDWATER_RADIUS_KM)
            )
        except HubeauError as err:
            problems.append(f"groundwater probe request failed: {err}")
            return problems

        if not active_groundwater:
            problems.append("groundwater probe: no real-time station near Strasbourg")
            return problems

        reference = (
            REFERENCE_GROUNDWATER_STATION
            if REFERENCE_GROUNDWATER_STATION in active_groundwater
            else sorted(active_groundwater)[0]
        )

        try:
            problems.extend(
                check_groundwater_stations(
                    await client.async_get_groundwater_stations(
                        sorted(active_groundwater)[:20]
                    )
                )
            )
            problems.extend(
                check_groundwater_series(
                    f"{reference} series",
                    await client.async_get_groundwater_series(reference),
                )
            )
        except HubeauError as err:
            problems.append(f"groundwater request failed: {err}")

    return problems


def main() -> int:
    """Run the check and print a report; return the process exit code."""
    problems = asyncio.run(_check_live())

    if not problems:
        print(
            "OK: the Hub'Eau stations, units and the reference gauge "
            f"({REFERENCE_STATION}) and groundwater series match what Hydro "
            "Monitor expects."
        )
        return 0

    print(f"Hub'Eau API drift detected ({len(problems)} problem(s)):")
    for problem in problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
