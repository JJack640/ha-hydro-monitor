"""Real eHYD captures (tools/ehyd_discovery.py) for the tests."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

INVENTORY_DIR = Path(__file__).resolve().parent.parent / "ehyd_inventory"

# When the captures were taken: the freshness filter is judged at this time.
CAPTURED_AT = datetime(2026, 12, 10, 20, 47, tzinfo=UTC)

BANGS = 200014  # the Rhine, discharge, Vorarlberg
ACHAU = 300012  # groundwater, Lower Austria
OBERTRUM = 203612  # a lake in Salzburg, water level in cm
NEUSIEDL = 203003  # not necessarily present: looked up by name in the tests


def _load_gz(name: str) -> dict[str, Any]:
    return json.loads(gzip.decompress((INVENTORY_DIR / name).read_bytes()))


def surface() -> list[dict[str, Any]]:
    """Return the rows of `pegel_aktuell` (300 gauges)."""
    return _load_gz("pegel_aktuell.json.gz")["features"]


def groundwater() -> list[dict[str, Any]]:
    """Return the rows of `grundwasser_aktuell` (232 stations)."""
    return _load_gz("grundwasser_aktuell.json.gz")["features"]


def answer(name: str) -> dict[str, Any]:
    """Return one captured answer (`station_surface`, ...)."""
    return json.loads((INVENTORY_DIR / f"{name}.json").read_text("utf-8"))


def row(rows: list[dict[str, Any]], hzbnr: int) -> dict[str, Any]:
    """Return the row of a station by number."""
    return next(r for r in rows if r["properties"]["hzbnr"] == hzbnr)


def collection(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Wrap rows like the service answers."""
    return {"type": "FeatureCollection", "numberMatched": len(rows), "features": rows}


# Captured from the website's diagram endpoints on 2026-12-13 (18:35 local time).
DIAGRAM_CAPTURED_AT = datetime(2026, 12, 13, 17, 40, tzinfo=UTC)
LORUENS = 347179  # groundwater, Vorarlberg, statistics since 1996
ACHENKIRCH = 360669  # groundwater, Tyrol, 3 years, no statistics published
PLATZL = 206763  # a stage gauge in Upper Austria


def diagram(name: str) -> dict[str, Any] | None:
    """Return a captured diagram answer (`diagram_pegel_q`, ...)."""
    path = INVENTORY_DIR / f"{name}.json"

    if not path.exists():
        path = INVENTORY_DIR / f"{name}.json.gz"

        return json.loads(gzip.decompress(path.read_bytes()))

    return json.loads(path.read_text("utf-8"))
