"""Real Rijkswaterstaat captures (tools/rws_discovery.py) for the tests."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

INVENTORY_DIR = Path(__file__).resolve().parent.parent / "rws_inventory"

# When the captures were taken: freshness is judged at this time.
CAPTURED_AT = datetime(2026, 12, 13, 18, 53, tzinfo=UTC)

LOBITH = "lobith.bovenrijn.tolkamer"  # level and discharge
LOBITH_HARBOUR = "lobith.bovenrijn.haven"  # level only: a harbour, not live
MAASTRICHT = "maastricht.borgharen.maas.beneden"  # level in NAP and in TAW
YERSEKE = "yerseke"  # tidal
LOCK = "erp.sluis5.boven"  # a canal above a lock
EEMDIJK = "eemdijk"  # tidal discharge
HELMOND = "helmond.guldenaa"
SILENT = "alblasserdam"  # has water levels, none of the last day

# Where the nearest locations are for a Munich-based Home Assistant.
MUNICH = {"latitude": 48.167, "longitude": 11.41}


def _gz(name: str) -> dict[str, Any]:
    return json.loads(gzip.decompress((INVENTORY_DIR / f"{name}.json.gz").read_bytes()))


def catalog() -> dict[str, Any]:
    """Return the catalogue, trimmed to the reference locations."""
    return _gz("catalogus")


def latest_all() -> dict[str, Any]:
    """Return the latest values of the reference locations (both quantities)."""
    return _gz("latest_all")


def latest(code: str) -> dict[str, Any]:
    """Return the latest values of one location."""
    return _gz(f"latest_{code}")


def series(code: str, measurement_type: str) -> dict[str, Any]:
    """Return three days of a location (`water_level` or `discharge`)."""
    return _gz(f"series_{code}_{measurement_type}")


def error(name: str) -> dict[str, Any]:
    """Return a captured error: `{"status": 400, "body": {...}}`."""
    return json.loads((INVENTORY_DIR / f"error_{name}.json").read_text("utf-8"))
