"""eHYD (Austria) station catalog: nearby stations and search by name."""

from __future__ import annotations

import asyncio
import unicodedata
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.location import distance

from ...models import HydroMeasurementType, HydroStation
from .api import EhydClient, EhydConnectionError
from .const import CATALOG_BUDGET_SECONDS, COLLECTION_BY_TYPE
from .mapper import (
    delivers_now,
    measurement_type_of,
    station_from_ehyd,
    station_number,
)


def _normalise(text: str) -> str:
    """Lower-case and strip accents, so "Worgl" finds "Wörgl"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())

    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _label(row: dict[str, Any]) -> str:
    """Return the text a name search looks in."""
    properties = row.get("properties") or {}

    return " ".join(
        str(properties.get(key) or "")
        for key in ("messstelle", "gewaesser", "hydrodienst", "bundesland", "hzbnr")
    )


def _distance_km(row: dict[str, Any], latitude: float, longitude: float) -> float:
    """Return the distance of a row from a point (infinity without a position)."""
    coordinates = (row.get("geometry") or {}).get("coordinates") or []

    if len(coordinates) < 2:
        return float("inf")

    return round(
        distance(latitude, longitude, float(coordinates[1]), float(coordinates[0]))
        / 1000,
        1,
    )


class EhydCatalog:
    """Find eHYD stations near a point or by name.

    The whole country is one small request per collection (about 15 KB), read
    once per config flow. Only stations that deliver a recent value are offered.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the eHYD catalog."""
        self._client = EhydClient(async_get_clientsession(hass))
        self._rows: dict[str, list[dict[str, Any]]] = {}

    async def _async_rows(self, collection: str) -> list[dict[str, Any]]:
        """Return the rows of a collection (once per catalog instance)."""
        if collection not in self._rows:
            self._rows[collection] = await self._client.async_get_stations(collection)

        return self._rows[collection]

    async def _async_candidates(
        self,
        measurement_type: HydroMeasurementType,
        latitude: float,
        longitude: float,
    ) -> list[tuple[float, dict[str, Any]]]:
        """Return the stations delivering this type now, nearest first."""
        groundwater = measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL
        rows = await self._async_rows(COLLECTION_BY_TYPE[measurement_type])

        return sorted(
            (
                (_distance_km(row, latitude, longitude), row)
                for row in rows
                if station_number(row)
                and measurement_type_of(row, groundwater=groundwater) is measurement_type
                and delivers_now(row, groundwater=groundwater)
            ),
            key=lambda item: (
                item[0],
                str((item[1].get("properties") or {}).get("messstelle")),
            ),
        )

    async def async_nearby_stations(
        self,
        measurement_type: HydroMeasurementType,
        *,
        latitude: float,
        longitude: float,
        limit: int | None = None,
    ) -> list[HydroStation]:
        """Return the nearest stations delivering a type, with their distance.

        There is no radius: Austria is small and the list is sorted by distance.
        """
        if measurement_type not in COLLECTION_BY_TYPE:
            return []

        candidates = await self._with_budget(
            self._async_candidates(measurement_type, latitude, longitude)
        )

        if limit is not None:
            candidates = candidates[:limit]

        return [
            station_from_ehyd(row, measurement_type, distance_km)
            for distance_km, row in candidates
        ]

    async def async_search_stations(
        self,
        measurement_type: HydroMeasurementType,
        query: str,
        *,
        latitude: float,
        longitude: float,
        limit: int,
    ) -> list[HydroStation]:
        """Return up to `limit` stations matching a name, nearest first.

        Matches station name, river, state (or the service's name) and number,
        ignoring case and accents: the default search only looks at the name.
        """
        if measurement_type not in COLLECTION_BY_TYPE:
            return []

        needle = _normalise(query.strip())

        if not needle:
            return []

        candidates = await self._with_budget(
            self._async_candidates(measurement_type, latitude, longitude)
        )

        return [
            station_from_ehyd(row, measurement_type, distance_km)
            for distance_km, row in candidates
            if needle in _normalise(_label(row))
        ][:limit]

    @staticmethod
    async def _with_budget(awaitable):
        """Await with a time budget; a hanging service becomes a provider error."""
        try:
            async with asyncio.timeout(CATALOG_BUDGET_SECONDS):
                return await awaitable
        except TimeoutError as err:
            raise EhydConnectionError(
                f"The service did not answer within {CATALOG_BUDGET_SECONDS} seconds"
            ) from err
