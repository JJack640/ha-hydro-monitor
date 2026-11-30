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
* `piezo_active.json`, `piezo_stations.json`, `piezo_series_<code>.json`:
  groundwater (piezometry v1) in an Alsace box: the stations with a real-time
  series in the last day, their details, and the hourly series of two of them,
* `obs_elab_<station>_<quantity>.json.gz`, `recent_<station>_<H|Q>.json`,
  `vigicrues_<station>_<H|Q>.json`: the daily values of 30 years (gzip: ~0.5 MB
  each), the last 6 hours at the stations' own pace, and Vigicrues' answer
  (`python -m tools.hubeau_discovery --only reference` captures just these),
* `summary.json`: counts and units the provider relies on.

Hub'Eau sometimes lets a request hang, so every request is tried up to three
times. Run from the repository root:

    python -m tools.hubeau_discovery
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientTimeout

from custom_components.hydro_monitor.providers.hubeau.const import (
    BASE_URL,
    GROUNDWATER_PROBE_WINDOW,
    GROUNDWATER_SERIES_ROWS,
    GROUNDWATER_STATION_FIELDS,
    HISTORY_DAYS,
    HISTORY_TIMESTEP_MINUTES,
    PIEZOMETRY_BASE_URL,
    PROBE_WINDOW,
    RECENT_HOURS,
    RECENT_ROWS,
    REFERENCE_YEARS,
    STATION_FIELDS,
    VIGICRUES_URL,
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


# The Rhine at Strasbourg: water level and discharge, a long history (since 2013),
# discharge mostly "doubtful" (so no discharge reference), and a Vigicrues series.
REFERENCE_STATION = "A061005051"

# Groundwater: a box around the Vosges and the Alsace plain (the "nappe
# d'Alsace" and the sandstone aquifers) and two stations whose measurement mark
# lies above (Schorbach: at) and below (Voyer) the ground.
PIEZO_BBOX = "7.0,48.0,8.5,49.2"
PIEZO_SAMPLE_STATIONS = ("01673X0009/F", "02327X0032/F")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(path: Path, data: Any, *, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


async def _get(
    session: ClientSession,
    path: str,
    *,
    base_url: str = BASE_URL,
    **params: Any,
) -> tuple[int, Any]:
    for attempt in range(3):
        try:
            async with session.get(
                f"{base_url}/{path}",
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


async def _get_url(session: ClientSession, url: str, **params: Any) -> tuple[int, Any]:
    """GET any URL (Vigicrues) with the same retries."""
    for attempt in range(3):
        try:
            async with session.get(
                url, params=params, headers=HEADERS, timeout=ClientTimeout(total=45)
            ) as response:
                return response.status, await response.json(content_type=None)
        except (TimeoutError, OSError):
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def _discover_reference(output_dir: Path, now: datetime) -> dict[str, Any]:
    """Capture the daily history, the recent rows and Vigicrues' answer."""
    summary: dict[str, Any] = {}

    async with ClientSession() as session:
        start = now.replace(year=now.year - REFERENCE_YEARS, day=min(now.day, 28))
        for quantity in ("HIXnJ", "QIXnJ", "QmnJ"):
            _, body = await _get(
                session,
                "obs_elab",
                code_entite=REFERENCE_STATION,
                grandeur_hydro_elab=quantity,
                date_debut_obs_elab=start.date().isoformat(),
                size=20000,
                fields="date_obs_elab,resultat_obs_elab,code_statut,code_qualification",
            )
            path = output_dir / f"obs_elab_{REFERENCE_STATION}_{quantity}.json.gz"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(
                gzip.compress(
                    json.dumps(
                        {"data": body["data"]}, ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-8"),
                    mtime=0,
                )
            )
            summary[f"obs_elab_{quantity}_rows"] = len(body["data"])

        for grandeur in ("H", "Q"):
            _, body = await _get(
                session,
                "observations_tr",
                code_entite=REFERENCE_STATION,
                grandeur_hydro=grandeur,
                date_debut_obs=_iso(now - timedelta(hours=RECENT_HOURS)),
                size=RECENT_ROWS,
                sort="desc",
                fields="code_station,date_obs,resultat_obs,libelle_qualification_obs",
            )
            _write(output_dir / f"recent_{REFERENCE_STATION}_{grandeur}.json", body)
            summary[f"recent_{grandeur}_rows"] = len(body["data"])

            _, vigicrues = await _get_url(
                session,
                VIGICRUES_URL,
                CdStationHydro=REFERENCE_STATION,
                GrdSerie=grandeur,
                FormatSortie="simple",
            )
            serie = vigicrues["Serie"]
            serie["ObssHydro"] = serie["ObssHydro"][-60:]
            _write(output_dir / f"vigicrues_{REFERENCE_STATION}_{grandeur}.json", vigicrues)
            summary[f"vigicrues_{grandeur}_points"] = len(serie["ObssHydro"])

    return summary


async def _discover_groundwater(
    session: ClientSession, output_dir: Path, now: datetime
) -> dict[str, Any]:
    """Capture the piezometry responses; return the figures for the summary."""
    _, active = await _get(
        session,
        "chroniques_tr",
        base_url=PIEZOMETRY_BASE_URL,
        bbox=PIEZO_BBOX,
        date_debut_mesure=_iso(now - GROUNDWATER_PROBE_WINDOW),
        size=20000,
        fields="code_bss,latitude,longitude",
    )
    _write(output_dir / "piezo_active.json", active, compact=True)
    codes = sorted({row["code_bss"] for row in active["data"]})

    _, stations = await _get(
        session,
        "stations",
        base_url=PIEZOMETRY_BASE_URL,
        code_bss=",".join(codes),
        size=len(codes),
        format="json",
        fields=",".join(GROUNDWATER_STATION_FIELDS),
    )
    _write(output_dir / "piezo_stations.json", stations)

    for code in PIEZO_SAMPLE_STATIONS:
        _, series = await _get(
            session,
            "chroniques_tr",
            base_url=PIEZOMETRY_BASE_URL,
            code_bss=code,
            sort="desc",
            size=GROUNDWATER_SERIES_ROWS,
            fields="date_mesure,niveau_eau_ngf",
        )
        _write(
            output_dir / f"piezo_series_{code.replace('/', '_')}.json",
            series,
            compact=True,
        )

    return {"bbox": PIEZO_BBOX, "real_time_stations": codes}


async def _discover(output_dir: Path, only: str = "all") -> None:
    if only == "reference":
        summary = await _discover_reference(output_dir, datetime.now(UTC))
        path = output_dir / "summary.json"
        existing = json.loads(path.read_text("utf-8")) if path.exists() else {}
        existing["reference"] = {**summary, "captured_at": datetime.now(UTC).isoformat()}
        _write(path, existing)
        print(f"Wrote the reference fixtures to {output_dir}")
        return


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

        piezo = await _discover_groundwater(session, output_dir, now)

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
                "groundwater": piezo,
            },
        )
        print(f"Wrote fixtures to {output_dir}")


def main() -> None:
    """Run the discovery."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--only",
        choices=["all", "reference"],
        default="all",
        help="reference: only the daily history, recent rows and Vigicrues captures",
    )
    args = parser.parse_args()
    asyncio.run(_discover(args.output_dir, args.only))


if __name__ == "__main__":
    main()
