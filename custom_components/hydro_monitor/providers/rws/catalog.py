"""Rijkswaterstaat (Netherlands) station catalog: nearby locations and search by name."""

from __future__ import annotations

import asyncio
import unicodedata
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util.location import distance

from ...models import HydroMeasurementType, HydroStation
from .api import RwsClient, RwsConnectionError
from .const import CATALOG_BUDGET_SECONDS, QUANTITY_BY_TYPE
from .mapper import code_of, datum_of, delivers_now, locations_by_type, station_from_rws


def _normalise(text: str) -> str:
    """Lower-case and strip accents, so "Maasluis" matches in any spelling."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())

    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _distance_km(location: dict[str, Any], latitude: float, longitude: float) -> float:
    """Return the distance of a location from a point (infinity without a position)."""
    try:
        return round(
            distance(latitude, longitude, float(location["Lat"]), float(location["Lon"]))
            / 1000,
            1,
        )
    except (KeyError, TypeError, ValueError):
        return float("inf")


class RwsCatalog:
    """Find Rijkswaterstaat locations near a point or by name.

    Two requests per quantity, read once per config flow: the catalogue of all
    locations (1.7 MB) and the latest values of the ones that have the quantity
    (3.6 MB for the 706 water levels), because most locations have no value
    younger than a day. Only the ones that deliver are offered.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the catalog."""
        self._client = RwsClient(async_get_clientsession(hass))
        self._locations: dict[HydroMeasurementType, dict[str, dict[str, Any]]] | None = None
        self._delivering: dict[HydroMeasurementType, dict[str, str | None]] = {}

    async def _async_candidates(
        self,
        measurement_type: HydroMeasurementType,
        latitude: float,
        longitude: float,
    ) -> list[tuple[float, dict[str, Any], str | None]]:
        """Return the locations delivering this type now, nearest first."""
        if self._locations is None:
            self._locations = locations_by_type(await self._client.async_get_catalog())

        locations = self._locations[measurement_type]

        if measurement_type not in self._delivering:
            groups = await self._client.async_get_latest(
                list(locations), [measurement_type]
            )
            by_code: dict[str, list[dict[str, Any]]] = {}

            for group in groups:
                code = code_of(group)

                if code in locations:
                    by_code.setdefault(code, []).append(group)

            self._delivering[measurement_type] = {
                code: datum_of(group)
                for code, grouped in by_code.items()
                if (group := delivers_now(grouped, measurement_type)) is not None
            }

        return sorted(
            (
                (_distance_km(locations[code], latitude, longitude), locations[code], datum)
                for code, datum in self._delivering[measurement_type].items()
            ),
            key=lambda item: (item[0], str(item[1].get("Naam"))),
        )

    async def async_nearby_stations(
        self,
        measurement_type: HydroMeasurementType,
        *,
        latitude: float,
        longitude: float,
        limit: int | None = None,
    ) -> list[HydroStation]:
        """Return the nearest locations delivering a type, with their distance.

        There is no radius: the list is sorted by distance.
        """
        if measurement_type not in QUANTITY_BY_TYPE:
            return []

        candidates = await self._with_budget(
            self._async_candidates(measurement_type, latitude, longitude)
        )

        if limit is not None:
            candidates = candidates[:limit]

        return [
            station_from_rws(location, (measurement_type,), datum=datum, distance_km=km)
            for km, location, datum in candidates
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
        """Return up to `limit` locations whose name matches, nearest first."""
        if measurement_type not in QUANTITY_BY_TYPE:
            return []

        needle = _normalise(query.strip())

        if not needle:
            return []

        candidates = await self._with_budget(
            self._async_candidates(measurement_type, latitude, longitude)
        )

        return [
            station_from_rws(location, (measurement_type,), datum=datum, distance_km=km)
            for km, location, datum in candidates
            if needle in _normalise(f"{location.get('Naam') or ''} {location.get('Code')}")
        ][:limit]

    @staticmethod
    async def _with_budget(awaitable):
        """Await with a time budget; a hanging service becomes a provider error."""
        try:
            async with asyncio.timeout(CATALOG_BUDGET_SECONDS):
                return await awaitable
        except TimeoutError as err:
            raise RwsConnectionError(
                f"The service did not answer within {CATALOG_BUDGET_SECONDS} seconds"
            ) from err
