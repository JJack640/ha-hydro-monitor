"""Real Hub'Eau captures (tools/hubeau_discovery.py) for the tests."""

from __future__ import annotations

import gzip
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


# Groundwater (piezometry): two real-time stations of an Alsace box.
SCHORBACH = "01673X0009/F"  # measurement mark at ground level
VOYER = "02327X0032/F"
PIEZO_BBOX = (7.0, 48.0, 8.5, 49.2)


def piezo_active() -> list[dict[str, Any]]:
    """Return the series rows (code and position) of the last day."""
    return load("piezo_active.json")["data"]


def piezo_stations() -> list[dict[str, Any]]:
    """Return the details of the six real-time stations of the box."""
    return load("piezo_stations.json")["data"]


def piezo_series(code: str) -> list[dict[str, Any]]:
    """Return the hourly series of a station, newest first."""
    return load(f"piezo_series_{code.replace('/', '_')}.json")["data"]


# The Rhine at Strasbourg: 13 years of daily values (the discharge is mostly
# "doubtful": no discharge reference), recent rows, and Vigicrues' answer.
STRASBOURG = "A061005051"


def obs_elab(quantity: str) -> list[dict[str, Any]]:
    """Return the daily values (30 years requested, 2013 on) of a quantity."""
    path = INVENTORY_DIR / f"obs_elab_{STRASBOURG}_{quantity}.json.gz"

    return json.loads(gzip.decompress(path.read_bytes()))["data"]


def recent(grandeur: str) -> list[dict[str, Any]]:
    """Return the rows of the last 6 hours at the station's own pace, newest first."""
    return load(f"recent_{STRASBOURG}_{grandeur}.json")["data"]


def vigicrues(grandeur: str) -> dict[str, Any]:
    """Return Vigicrues' answer (the last 60 points, epoch milliseconds)."""
    return load(f"vigicrues_{STRASBOURG}_{grandeur}.json")
