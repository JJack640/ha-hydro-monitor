"""Real Hub'Eau captures (tools/hubeau_discovery.py) for the tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

INVENTORY_DIR = Path(__file__).resolve().parent.parent / "hubeau_inventory"

KEHL = "A060005050"  # the Rhine, H every 15 minutes, Q sparse and "Douteuse"
HEULACH = "A053074201"  # a small river, H and Q every 10 minutes


def load(name: str) -> Any:
    """Return one captured JSON file."""
    return json.loads((INVENTORY_DIR / name).read_text("utf-8"))


def stations() -> list[dict[str, Any]]:
    """Return the stations in service within 25 km of Strasbourg."""
    return load("stations_radius.json")["data"]


def probe(grandeur: str) -> set[str]:
    """Return the stations that reported a quantity in the capture window."""
    return {row["code_station"] for row in load(f"probe_{grandeur}.json")["data"]}


def latest(station: str, grandeur: str) -> dict[str, Any]:
    """Return the newest observation row of a station."""
    return load(f"latest_{station}_{grandeur}.json")["data"][0]


def history(station: str, grandeur: str) -> list[dict[str, Any]]:
    """Return the hourly history rows of a station."""
    return load(f"history_{station}_{grandeur}.json")["data"]


def national_sample() -> dict[str, Any]:
    """Return a sample of the national list with its total count."""
    return load("stations_national_sample.json")
