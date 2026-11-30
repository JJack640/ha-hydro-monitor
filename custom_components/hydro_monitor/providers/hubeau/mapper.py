"""Map Hub'Eau responses to Hydro Monitor models."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, datetime
from typing import Any, Final

from ...models import (
    HydroDerivedValue,
    HydroMeasurementType,
    HydroObservation,
    HydroReference,
    HydroStation,
)
from ..reference import MIN_DAYS, build_reference
from ..series import as_float, observation_from_series, parse_timestamp
from .const import (
    DOUBTFUL_QUALIFICATION,
    GROUNDWATER_DEPTH_UNIT,
    GROUNDWATER_STATION_PAGE_URL,
    GROUNDWATER_UNIT,
    HUBEAU_DIVISOR,
    HUBEAU_UNIT,
    INSTITUTION_GROUNDWATER,
    INSTITUTION_HYDRO,
    LICENSE_NAME,
    REFERENCE_STATUSES,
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
        name=_clean(data.get("libelle_station")) or code,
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
    recent: list[dict[str, Any]] | dict[str, Any] | None,
) -> HydroObservation:
    """Map the hourly history and the observations of the last hours.

    The history gives the trends and extremes; `recent` (newest first, or just
    the newest row) is more recent than the last hourly point and at the
    station's own pace: its first row is the value and the rows of the last hour
    give the 1-hour trend. Values are converted from mm and l/s to cm and m³/s.
    """
    divisor = HUBEAU_DIVISOR[measurement_type]
    points: dict[datetime, float] = {}
    recent_rows = [recent] if isinstance(recent, dict) else list(recent or [])
    latest = recent_rows[0] if recent_rows else None

    for row in [*history, *recent_rows]:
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


def _clean(text: Any) -> str | None:
    """Return a name without the padding the station lists leave on it."""
    if not isinstance(text, str):
        return None

    return " ".join(text.split()) or None


def reference_from_hubeau(
    rows: list[dict[str, Any]],
    measurement_type: HydroMeasurementType,
    quantity: str,
) -> tuple[HydroReference | None, str | None]:
    """Build the station's reference from the daily values of `obs_elab`.

    Returns the reference, or None and the reason there is none. A value counts
    when its validation status is "pre-validated" or "validated" (or absent) and
    its qualification is not "doubtful". Values are converted from mm and l/s to
    cm and m³/s.
    """
    divisor = HUBEAU_DIVISOR[measurement_type]
    values: list[tuple[date, float]] = []
    excluded = 0

    for row in rows:
        value = as_float(row.get("resultat_obs_elab"))
        day_text = row.get("date_obs_elab")

        if value is None or not isinstance(day_text, str):
            continue

        status = row.get("code_statut")
        qualification = row.get("code_qualification")

        if (status is not None and status not in REFERENCE_STATUSES) or (
            qualification == DOUBTFUL_QUALIFICATION
        ):
            excluded += 1
            continue

        try:
            day = date.fromisoformat(day_text[:10])
        except ValueError:
            continue

        values.append((day, value / divisor))

    if not rows:
        return None, f"no daily values ({quantity}) are published for this station"

    reference = build_reference(
        values,
        quantity=quantity,
        unit=HUBEAU_UNIT[measurement_type],
        excluded=excluded,
    )

    if reference is None:
        return None, (
            f"only {len(values)} usable daily values ({quantity}; {excluded} not "
            f"validated or doubtful), at least {MIN_DAYS} needed"
        )

    return reference, None


def _first_text(value: Any) -> str | None:
    """Return the first non-empty string of a list, or None."""
    if not isinstance(value, list):
        return None

    return next((item for item in value if isinstance(item, str) and item), None)


def groundwater_station_from_hubeau(
    data: dict[str, Any],
    distance_km: float | None = None,
) -> HydroStation:
    """Map a Hub'Eau piezometry station.

    `altitude_station` is the ground level, which the depth below ground is
    calculated from. The station list writes it as text, the series as a
    number; both are accepted.
    """
    code = str(data["code_bss"])
    commune = data.get("nom_commune")

    return HydroStation(
        provider="hubeau",
        station_id=code,
        name=_clean(data.get("libelle_pe")) or code,
        measurement_types=(HydroMeasurementType.GROUNDWATER_LEVEL,),
        latitude=as_float(data.get("y")),
        longitude=as_float(data.get("x")),
        country_code="FR",
        locality=commune if isinstance(commune, str) and commune else None,
        elevation_ground=as_float(data.get("altitude_station")),
        elevation_system="NGF",
        hydrogeological_region=_first_text(data.get("noms_masse_eau_edl")),
        hydrogeological_region_code=_first_text(data.get("codes_masse_eau_edl")),
        institution=INSTITUTION_GROUNDWATER,
        license_name=LICENSE_NAME,
        source_url=GROUNDWATER_STATION_PAGE_URL.format(code_bss=code),
        distance_km=distance_km,
    )


def groundwater_observation_from_hubeau(
    series: list[dict[str, Any]],
    elevation_ground: float | None,
) -> HydroObservation:
    """Map the hourly groundwater levels (metres above sea level, NGF).

    The depth below ground is the ground level minus the water level. Hub'Eau's
    own `profondeur_nappe` is measured from the top of the piezometer, which
    sits up to a metre or two above or below the ground, so it is not used.
    """
    points: dict[datetime, float] = {}

    for row in series:
        timestamp = parse_timestamp(row.get("date_mesure"))
        level = as_float(row.get("niveau_eau_ngf"))

        if timestamp is not None and level is not None:
            points[timestamp] = level

    observation = observation_from_series(
        HydroMeasurementType.GROUNDWATER_LEVEL,
        list(points.items()),
        GROUNDWATER_UNIT,
        hourly_trend=False,
    )

    if observation.value is None or elevation_ground is None:
        return observation

    return replace(
        observation,
        depth_below_ground=HydroDerivedValue(
            value=round(elevation_ground - observation.value, 3),
            unit=GROUNDWATER_DEPTH_UNIT,
        ),
    )
