"""Capture real Hub'Eau responses as test fixtures.

Writes to `hubeau_inventory/` (hydrometry v2, around Strasbourg, where the
Rhine, a small river and German border gauges lie):

* `stations_radius_page1.json`, `stations_radius_page2.json`: the stations in
  service within 25 km, two pages of 5, with the paging links,
* `stations_radius.json`: the same area in one page,
* `stations_national_sample.json`: a sample of the national list of stations
  in service, with its total count,
* `probe_H.json`, `probe_Q.json`: which stations reported in the last 3 hours,
* `latest_<station>_<H|Q>.json`: the newest observation,
* `history_<station>_<H|Q>.json`: 27 days, one value per hour,
* `errors.json`: how the API answers a start that is too old and an unknown
  station,
* `summary.json`: counts and units the provider relies on.

Hub'Eau sometimes lets a request hang, so every request is tried up to three
times. Run from the repository root:

    python -m tools.hubeau_discovery
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientTimeout

from custom_components.hydro_monitor.providers.hubeau.const import (
    BASE_URL,
    HISTORY_DAYS,
    HISTORY_TIMESTEP_MINUTES,
    PROBE_WINDOW,
    STATION_FIELDS,
)

DEFAULT_OUTPUT_DIR = Path("hubeau_inventory")
STRASBOURG = (48.58, 7.75)
RADIUS_KM = 25
HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Home Assistant Hydro Monitor discovery",
}
FIELDS = ",".join(STATION_FIELDS)
# Stations used for the single-station captures: the Rhine at Kehl (both
# quantities on one station) and a small river.
SAMPLE_STATIONS = {
    "A060005050": "Le Rhin en Allemagne [Kehl-Kronenhof]",
    "A053074201": "Le ruisseau le Heulachgraben à Friesenheim",
}


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(path: Path, data: Any, *, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


async def _get(session: ClientSession, path: str, **params: Any) -> tuple[int, Any]:
    for attempt in range(3):
        try:
            async with session.get(
                f"{BASE_URL}/{path}",
                params=params,
                headers=HEADERS,
                timeout=ClientTimeout(total=45),
            ) as response:
                try:
                    return response.status, await response.json(content_type=None)
                except ValueError:
                    return response.status, await response.text()
        except (TimeoutError, OSError):
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def _discover(output_dir: Path) -> None:
    lat, lon = STRASBOURG
    now = datetime.now(UTC)
    radius = {"latitude": lat, "longitude": lon, "distance": RADIUS_KM}

    async with ClientSession() as session:
        stations_query = {
            **radius, "en_service": 1, "format": "json", "fields": FIELDS
        }
        for page in (1, 2):
            _, body = await _get(
                session, "referentiel/stations", **stations_query, size=5, page=page
            )
            _write(output_dir / f"stations_radius_page{page}.json", body)
        _, radius_stations = await _get(
            session, "referentiel/stations", **stations_query, size=1000
        )
        _write(output_dir / "stations_radius.json", radius_stations)

        _, national = await _get(
            session,
            "referentiel/stations",
            en_service=1,
            size=5000,
            format="json",
            fields=FIELDS,
        )
        wanted = ("strasbourg", "kehl", "rhin")
        sample = [
            station
            for station in national["data"]
            if any(
                word in " ".join(
                    str(station.get(key) or "")
                    for key in ("libelle_station", "libelle_cours_eau", "libelle_commune")
                ).lower()
                for word in wanted
            )
        ][:40]
        sample += [s for s in national["data"] if s not in sample][:20]
        _write(
            output_dir / "stations_national_sample.json",
            {"count": national["count"], "data": sample},
        )

        since = _iso(now - PROBE_WINDOW)
        probes: dict[str, set[str]] = {}
        for grandeur in ("H", "Q"):
            _, body = await _get(
                session,
                "observations_tr",
                **radius,
                grandeur_hydro=grandeur,
                date_debut_obs=since,
                size=20000,
                fields="code_station",
            )
            _write(output_dir / f"probe_{grandeur}.json", body, compact=True)
            probes[grandeur] = {row["code_station"] for row in body["data"]}

        for station in SAMPLE_STATIONS:
            for grandeur in ("H", "Q"):
                _, latest = await _get(
                    session,
                    "observations_tr",
                    code_entite=station,
                    grandeur_hydro=grandeur,
                    size=1,
                    sort="desc",
                    fields="code_station,date_obs,resultat_obs,libelle_qualification_obs",
                )
                _write(output_dir / f"latest_{station}_{grandeur}.json", latest)
                _, history = await _get(
                    session,
                    "observations_tr",
                    code_entite=station,
                    grandeur_hydro=grandeur,
                    date_debut_obs=_iso(now - timedelta(days=HISTORY_DAYS)),
                    timestep=HISTORY_TIMESTEP_MINUTES,
                    size=2000,
                    fields="code_station,date_obs,resultat_obs",
                )
                _write(
                    output_dir / f"history_{station}_{grandeur}.json",
                    history,
                    compact=True,
                )

        errors: dict[str, Any] = {}
        status, body = await _get(
            session,
            "observations_tr",
            code_entite="A060005050",
            grandeur_hydro="H",
            date_debut_obs=_iso(now - timedelta(days=31)),
            timestep=60,
            size=10,
        )
        errors["start_older_than_a_month"] = {"status": status, "body": body}
        status, body = await _get(
            session, "referentiel/stations", code_station="ZZZZZZZZZZ", size=1
        )
        errors["unknown_station_list"] = {"status": status, "body": body}
        status, body = await _get(
            session,
            "observations_tr",
            code_entite="ZZZZZZZZZZ",
            grandeur_hydro="H",
            size=1,
            sort="desc",
        )
        errors["unknown_station_observations"] = {"status": status, "body": body}
        _write(output_dir / "errors.json", errors)

        in_service = {s["code_station"] for s in radius_stations["data"]}
        _write(
            output_dir / "summary.json",
            {
                "captured_at": now.isoformat(),
                "centre": {"latitude": lat, "longitude": lon, "radius_km": RADIUS_KM},
                "national_in_service": national["count"],
                "in_service_in_radius": len(in_service),
                "with_H_in_last_3h": len(probes["H"] & in_service),
                "with_Q_in_last_3h": len(probes["Q"] & in_service),
                "with_both": len(probes["H"] & probes["Q"] & in_service),
                "with_neither": len(in_service - probes["H"] - probes["Q"]),
                "sample_stations": SAMPLE_STATIONS,
            },
        )
        print(f"Wrote fixtures to {output_dir}")


def main() -> None:
    """Run the discovery."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    asyncio.run(_discover(args.output_dir))


if __name__ == "__main__":
    main()
