"""Map Hub'Eau responses to Hydro Monitor models."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import Any, Final

from ...models import HydroMeasurementType, HydroObservation, HydroStation
from ..series import as_float, observation_from_series, parse_timestamp
from .const import (
    HUBEAU_DIVISOR,
    HUBEAU_UNIT,
    INSTITUTION_HYDRO,
    LICENSE_NAME,
    STATION_PAGE_URL,
)


# Small words that stay lower case inside a French commune name.
_PARTICLES: Final = frozenset(
    {"sur", "sous", "en", "et", "le", "la", "les", "de", "du", "des", "aux", "au", "lès"}
)
_NAME_PART: Final = re.compile(r"[\w']+|[^\w']+", re.UNICODE)


def _commune_name(commune: str | None) -> str | None:
    """Make a commune readable: "WALTENHEIM-SUR-ZORN" -> "Waltenheim-sur-Zorn".

    The station list writes communes in capitals.
    """
    if not isinstance(commune, str) or not commune.strip():
        return None

    parts = _NAME_PART.findall(commune.strip().lower())
    words = [index for index, part in enumerate(parts) if part[0].isalnum()]
    result: list[str] = []

    for index, part in enumerate(parts):
        if index == words[0] or part not in _PARTICLES:
            # "l'isle" -> "L'Isle": the letter after an apostrophe counts too.
            result.append("'".join(piece.capitalize() for piece in part.split("'")))
        else:
            result.append(part)

    return "".join(result)


def station_from_hubeau(
    data: dict[str, Any],
    measurement_types: tuple[HydroMeasurementType, ...],
    distance_km: float | None = None,
) -> HydroStation:
    """Map a Hub'Eau hydrometry station.

    The station list does not say which quantities a station delivers, so the
    caller passes the types it found data for.
    """
    code = str(data["code_station"])
    return HydroStation(
        provider="hubeau",
        station_id=code,
        name=data.get("libelle_station") or code,
        measurement_types=measurement_types,
        latitude=as_float(data.get("latitude_station")),
        longitude=as_float(data.get("longitude_station")),
        country_code="FR",
        locality=_commune_name(data.get("libelle_commune")),
        waterbody=data.get("libelle_cours_eau") or None,
        institution=INSTITUTION_HYDRO,
        license_name=LICENSE_NAME,
        source_url=STATION_PAGE_URL.format(code_station=code),
        distance_km=distance_km,
    )


def observation_from_hubeau(
    measurement_type: HydroMeasurementType,
    history: list[dict[str, Any]],
    latest: dict[str, Any] | None,
) -> HydroObservation:
    """Map the hourly history and the newest observation.

    The history gives the trends and extremes, the newest observation (which
    is more recent than the last hourly point) the value. Values are converted
    from mm and l/s to cm and m³/s.
    """
    divisor = HUBEAU_DIVISOR[measurement_type]
    points: dict[datetime, float] = {}

    for row in [*history, *([latest] if latest else [])]:
        timestamp = parse_timestamp(row.get("date_obs"))
        value = as_float(row.get("resultat_obs"))

        if timestamp is not None and value is not None:
            points[timestamp] = value / divisor

    observation = observation_from_series(
        measurement_type, list(points.items()), HUBEAU_UNIT[measurement_type]
    )

    quality = latest.get("libelle_qualification_obs") if latest else None

    return replace(
        observation,
        quality_flag=quality if isinstance(quality, str) and quality else None,
    )
