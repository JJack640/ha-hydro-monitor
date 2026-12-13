"""Capture real Rijkswaterstaat (Netherlands) responses as test fixtures.

Writes to `rws_inventory/` (the WaterWebservices of Rijkswaterstaat, JSON over
POST, no key). The full answers are too big to keep (the catalogue 1.7 MB, the
latest values of every water level 3.6 MB), so they are cut down to a few
reference locations that show every case the provider has to handle:

* `catalogus.json.gz`: the catalogue trimmed to the reference locations (and the
  counts of the whole in `summary.json`),
* `latest_all.json.gz`: the latest values of the reference locations (and a
  silent one) for water level and discharge, in one request like the config flow,
* `latest_<code>.json.gz`: one location's latest values, as the setup asks them,
* `series_<code>_<type>.json.gz`: three days at 10-minute steps,
* `error_*.json`: the answers to a bad location, a missing quantity and a period
  that is too long, and `no_content.json` for the request the service answers
  with HTTP 204 (an empty body),
* `summary.json`: counts and what the reference locations are.

Run from the repository root:

    python -m tools.rws_discovery

A new run replaces the captures the tests are tied to (their times, values and
the choice of the silent location): restore them (`git checkout rws_inventory`)
unless the tests are updated with them.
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

from custom_components.hydro_monitor.models import HydroMeasurementType as Type
from custom_components.hydro_monitor.providers.rws.const import (
    BASE_URL,
    COMPARTMENT,
    PATH_CATALOG,
    PATH_LATEST,
    PATH_SERIES,
    QUANTITY_BY_TYPE,
    REQUEST_UNIT_BY_TYPE,
)

DEFAULT_OUTPUT_DIR = Path("rws_inventory")
HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Home Assistant Hydro Monitor discovery",
}

LOBITH = "lobith.bovenrijn.tolkamer"  # the Rhine at the border: level and discharge
LOBITH_HARBOUR = "lobith.bovenrijn.haven"  # level; discharge answers "no content"
MAASTRICHT = "maastricht.borgharen.maas.beneden"  # the Meuse: level in NAP and in TAW
YERSEKE = "yerseke"  # tidal (Eastern Scheldt)
LOCK = "erp.sluis5.boven"  # a canal above a lock: a level of 12 m
EEMDIJK = "eemdijk"  # discharge, tidal, negative
HELMOND = "helmond.guldenaa"  # discharge, 0.0
REFERENCE = (LOBITH, LOBITH_HARBOUR, MAASTRICHT, YERSEKE, LOCK, EEMDIJK, HELMOND)
# Which series to keep (three days).
SERIES = (
    (LOBITH, Type.WATER_LEVEL),
    (LOBITH, Type.DISCHARGE),
    (YERSEKE, Type.WATER_LEVEL),
    (LOCK, Type.WATER_LEVEL),
    (EEMDIJK, Type.DISCHARGE),
)
SERIES_DAYS = 3


def _write(path: Path, data: Any, *, compress: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    if compress:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(raw, mtime=0))
        return

    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _metadata(measurement_type: Type) -> dict[str, Any]:
    return {
        "Compartiment": {"Code": COMPARTMENT},
        "Grootheid": {"Code": QUANTITY_BY_TYPE[measurement_type]},
        "Eenheid": {"Code": REQUEST_UNIT_BY_TYPE[measurement_type]},
    }


def _time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+00:00")


async def _post(session: ClientSession, path: str, body: dict[str, Any]) -> tuple[int, Any]:
    async with session.post(
        BASE_URL + path, json=body, headers=HEADERS, timeout=ClientTimeout(total=120)
    ) as response:
        text = await response.text()

        return response.status, (json.loads(text) if text.strip() else None)


def _latest_body(codes: list[str], types: list[Type]) -> dict[str, Any]:
    return {
        "LocatieLijst": [{"Code": code} for code in codes],
        "AquoPlusWaarnemingMetadataLijst": [{"AquoMetadata": _metadata(t)} for t in types],
    }


def _series_body(code: str, measurement_type: Type, start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "Locatie": {"Code": code},
        "AquoPlusWaarnemingMetadata": {"AquoMetadata": _metadata(measurement_type)},
        "Periode": {"Begindatumtijd": _time(start), "Einddatumtijd": _time(end)},
    }


def _trim_catalog(catalog: dict[str, Any], codes: set[str]) -> dict[str, Any]:
    """Keep the reference locations and what links them to water level and discharge."""
    locations = [l for l in catalog["LocatieLijst"] if l["Code"] in codes]
    ids = {l["Locatie_MessageID"] for l in locations}
    links = [j for j in catalog["AquoMetadataLocatieLijst"] if j["Locatie_MessageID"] in ids]
    wanted = {j["AquoMetaData_MessageID"] for j in links}
    metadata = [
        m
        for m in catalog["AquoMetadataLijst"]
        if m["AquoMetadata_MessageID"] in wanted
        and m["Compartiment"]["Code"] == COMPARTMENT
        and m["Grootheid"]["Code"] in QUANTITY_BY_TYPE.values()
    ]
    kept = {m["AquoMetadata_MessageID"] for m in metadata}

    return {
        "LocatieLijst": locations,
        "AquoMetadataLijst": metadata,
        "AquoMetadataLocatieLijst": [j for j in links if j["AquoMetaData_MessageID"] in kept],
    }


def _counts(catalog: dict[str, Any]) -> dict[str, int]:
    """Count the locations per quantity and unit in the whole catalogue."""
    metadata = {m["AquoMetadata_MessageID"]: m for m in catalog["AquoMetadataLijst"]}
    found: dict[str, set[int]] = {}

    for link in catalog["AquoMetadataLocatieLijst"]:
        m = metadata.get(link["AquoMetaData_MessageID"])

        if m and m["Compartiment"]["Code"] == COMPARTMENT:
            key = f'{m["Grootheid"]["Code"]} [{m["Eenheid"]["Code"]}]'
            found.setdefault(key, set()).add(link["Locatie_MessageID"])

    return {key: len(value) for key, value in sorted(found.items()) if key.split(" ")[0] in QUANTITY_BY_TYPE.values()}


async def _discover(output_dir: Path) -> None:
    now = datetime.now(UTC)
    both = [Type.WATER_LEVEL, Type.DISCHARGE]

    async with ClientSession() as session:
        _status, catalog = await _post(
            session,
            PATH_CATALOG,
            {"CatalogusFilter": {"Compartimenten": True, "Grootheden": True, "Eenheden": True}},
        )
        counts = _counts(catalog)

        # A silent location: it has water levels, but nothing younger than a day.
        status, everything = await _post(
            session,
            PATH_LATEST,
            _latest_body(
                [l["Code"] for l in catalog["LocatieLijst"]],
                [Type.WATER_LEVEL],
            ),
        )
        fresh: dict[str, bool] = {}

        for group in everything["WaarnemingenLijst"]:
            points = group["MetingenLijst"]
            code = group["Locatie"]["Code"]
            recent = bool(points) and now - datetime.fromisoformat(points[-1]["Tijdstip"]) <= timedelta(hours=24)
            fresh[code] = fresh.get(code, False) or recent

        silent = next(code for code, recent in sorted(fresh.items()) if not recent)
        codes = [*REFERENCE, silent]

        _write(output_dir / "catalogus.json.gz", _trim_catalog(catalog, set(codes)), compress=True)

        status, latest_all = await _post(session, PATH_LATEST, _latest_body(codes, both))
        _write(output_dir / "latest_all.json.gz", latest_all, compress=True)

        for code in (LOBITH, MAASTRICHT, YERSEKE, LOBITH_HARBOUR):
            _status, latest = await _post(session, PATH_LATEST, _latest_body([code], both))
            _write(output_dir / f"latest_{code}.json.gz", latest, compress=True)

        for code, measurement_type in SERIES:
            _status, series = await _post(
                session,
                PATH_SERIES,
                _series_body(code, measurement_type, now - timedelta(days=SERIES_DAYS), now),
            )
            _write(output_dir / f"series_{code}_{measurement_type.value}.json.gz", series, compress=True)

        errors = {}
        errors["unknown_location"] = await _post(session, PATH_LATEST, _latest_body(["nonexistent.station"], both))
        errors["no_metadata"] = await _post(session, PATH_LATEST, {"LocatieLijst": [{"Code": YERSEKE}]})
        errors["too_long"] = await _post(
            session, PATH_SERIES, _series_body(LOBITH, Type.WATER_LEVEL, now - timedelta(days=2000), now)
        )
        errors["no_content"] = await _post(
            session, PATH_SERIES, _series_body(LOBITH_HARBOUR, Type.DISCHARGE, now - timedelta(hours=26), now)
        )

        for name, (status, body) in errors.items():
            _write(output_dir / f"error_{name}.json", {"status": status, "body": body})

    _write(
        output_dir / "summary.json",
        {
            "captured_at": now.isoformat(),
            "locations": len(catalog["LocatieLijst"]),
            "locations_per_quantity": counts,
            "silent_water_level": silent,
            "reference": list(codes),
            "series_days": SERIES_DAYS,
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
