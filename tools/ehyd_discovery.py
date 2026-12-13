"""Capture real eHYD (Austria) responses as test fixtures.

Writes to `ehyd_inventory/` (OGC API Features of the BMLUK, "Downloaddienst
Hydrographie Österreich"):

* `pegel_aktuell.json.gz`, `grundwasser_aktuell.json.gz`: the complete current
  readings of all gauges and groundwater stations (gzip: ~17 and ~14 KB),
* `station_surface.json`, `station_groundwater.json`: one station through the
  CQL2 filter the fetcher uses,
* `station_unknown.json`: the answer for an id that does not exist,
* `summary.json`: counts and units the provider relies on.

Run from the repository root:

    python -m tools.ehyd_discovery
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aiohttp import ClientSession, ClientTimeout

from custom_components.hydro_monitor.providers.ehyd.const import (
    BASE_URL,
    COLLECTION_GROUNDWATER,
    COLLECTION_SURFACE,
)

DEFAULT_OUTPUT_DIR = Path("ehyd_inventory")
HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Home Assistant Hydro Monitor discovery",
}
# Bangs on the Rhine (Q, Vorarlberg) and Achau (groundwater, Lower Austria).
SURFACE_SAMPLE = 200014
GROUNDWATER_SAMPLE = 300012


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


async def _get(session: ClientSession, collection: str, **params: Any) -> Any:
    for attempt in range(3):
        try:
            async with session.get(
                f"{BASE_URL}/collections/{collection}/items",
                params={"f": "json", **params},
                headers=HEADERS,
                timeout=ClientTimeout(total=45),
            ) as response:
                return await response.json(content_type=None)
        except (TimeoutError, OSError):
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def _discover(output_dir: Path) -> None:
    async with ClientSession() as session:
        surface = await _get(session, COLLECTION_SURFACE)
        groundwater = await _get(session, COLLECTION_GROUNDWATER)
        _write(output_dir / "pegel_aktuell.json.gz", surface, compress=True)
        _write(output_dir / "grundwasser_aktuell.json.gz", groundwater, compress=True)

        for name, collection, hzbnr in (
            ("station_surface", COLLECTION_SURFACE, SURFACE_SAMPLE),
            ("station_groundwater", COLLECTION_GROUNDWATER, GROUNDWATER_SAMPLE),
            ("station_unknown", COLLECTION_SURFACE, 999999),
        ):
            _write(
                output_dir / f"{name}.json",
                await _get(
                    session,
                    collection,
                    **{"filter": f"hzbnr={hzbnr}", "filter-lang": "cql2-text"},
                ),
            )

    rows = surface["features"]
    _write(
        output_dir / "summary.json",
        {
            "captured_at": datetime.now(UTC).isoformat(),
            "surface_stations": len(rows),
            "surface_units": dict(
                Counter(
                    f'{r["properties"]["parameter"]} [{r["properties"]["einheit"]}]'
                    for r in rows
                )
            ),
            "surface_without_value": sum(r["properties"]["wert"] is None for r in rows),
            "groundwater_stations": len(groundwater["features"]),
            "groundwater_stale": sum(
                bool(r["properties"]["transp"]) for r in groundwater["features"]
            ),
            "sample_stations": {
                "surface": SURFACE_SAMPLE,
                "groundwater": GROUNDWATER_SAMPLE,
            },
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
