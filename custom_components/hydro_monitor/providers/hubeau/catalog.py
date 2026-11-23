"""Hub'Eau station catalog: nearby stations and search by name."""

from __future__ import annotations

import asyncio
import logging
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util.location import distance

from ...const import CATALOG_CACHE_HOURS, DOMAIN
from ...models import HydroMeasurementType, HydroStation
from .api import HubeauClient, HubeauConnectionError, HubeauError
from .const import (
    HYDRO_TO_HUBEAU_GRANDEUR,
    MAX_CODES_PER_REQUEST,
    MAX_SEARCH_RADIUS_KM,
    NEARBY_BUDGET_SECONDS,
    SEARCH_BUDGET_SECONDS,
)
from .mapper import station_from_hubeau

_LOGGER = logging.getLogger(__name__)

_STORAGE_VERSION: Final = 1
_STORAGE_KEY: Final = f"{DOMAIN}.hubeau_catalog"

# A search checks at most this many matches for data; a match list longer than
# the dropdown needs would only cost requests.
_MIN_SEARCH_CANDIDATES: Final = 100


def _normalise(text: str) -> str:
    """Lower-case and strip accents, so "Saone" finds "Saône"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())

    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _label(raw: dict[str, Any]) -> str:
    """Return the text a name search looks in."""
    return " ".join(
        str(raw.get(key) or "")
        for key in (
            "libelle_station",
            "libelle_cours_eau",
            "libelle_commune",
            "code_station",
        )
    )


class HubeauCatalog:
    """Find Hub'Eau stations near a point or by name.

    The station list does not tell which stations deliver data, so a station
    is only offered after it reported the wanted quantity in the last hours.
    Unlike the other catalogs this one does not list every station of a type
    (about 4200, and a check per station): nearby stations come from one
    radius request, name matches from a cached national list.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the Hub'Eau catalog."""
        self._client = HubeauClient(async_get_clientsession(hass))
        self._store: Store[dict[str, Any]] = Store(
            hass, _STORAGE_VERSION, _STORAGE_KEY
        )
        self._stations: list[dict[str, Any]] = []
        self._loaded_at: datetime | None = None
        self._cache_loaded = False

    # --- helpers ----------------------------------------------------------------

    @staticmethod
    def _distance_km(raw: dict[str, Any], latitude: float, longitude: float) -> float:
        """Return the distance of a raw station from a point."""
        station_lat = raw.get("latitude_station")
        station_lon = raw.get("longitude_station")

        if station_lat is None or station_lon is None:
            return float("inf")

        return round(
            distance(latitude, longitude, float(station_lat), float(station_lon))
            / 1000,
            1,
        )

    async def _async_with_data(
        self,
        measurement_type: HydroMeasurementType,
        candidates: list[tuple[float, dict[str, Any]]],
        limit: int | None,
    ) -> list[HydroStation]:
        """Return the candidates (nearest first) that deliver data.

        Asks for 100 candidates at a time and stops as soon as `limit` of them
        deliver data.
        """
        grandeur = HYDRO_TO_HUBEAU_GRANDEUR[measurement_type]
        stations: list[HydroStation] = []

        for start in range(0, len(candidates), MAX_CODES_PER_REQUEST):
            chunk = candidates[start : start + MAX_CODES_PER_REQUEST]
            active = await self._client.async_get_active_stations(
                [raw["code_station"] for _distance, raw in chunk], grandeur
            )

            stations.extend(
                station_from_hubeau(raw, (measurement_type,), distance_km)
                for distance_km, raw in chunk
                if raw["code_station"] in active
            )

            if limit is not None and len(stations) >= limit:
                break

        return stations if limit is None else stations[:limit]

    # --- nearby -----------------------------------------------------------------

    async def async_nearby_stations(
        self,
        measurement_type: HydroMeasurementType,
        *,
        latitude: float,
        longitude: float,
        limit: int | None = None,
    ) -> list[HydroStation]:
        """Return the nearest stations that deliver data for a type.

        Only stations within MAX_SEARCH_RADIUS_KM are considered; far from
        France the single list request comes back empty and nothing else is
        asked. `limit=None` returns every station within the radius. The call
        has a time budget (see NEARBY_BUDGET_SECONDS).
        """
        if measurement_type not in HYDRO_TO_HUBEAU_GRANDEUR:
            return []

        try:
            async with asyncio.timeout(NEARBY_BUDGET_SECONDS):
                return await self._async_nearby(
                    measurement_type, latitude, longitude, limit
                )
        except TimeoutError as err:
            raise HubeauConnectionError(
                f"Hub'Eau did not answer within {NEARBY_BUDGET_SECONDS} seconds"
            ) from err

    async def _async_nearby(
        self,
        measurement_type: HydroMeasurementType,
        latitude: float,
        longitude: float,
        limit: int | None,
    ) -> list[HydroStation]:
        """Return the nearest stations that deliver data (no time budget)."""

        raw_stations = await self._client.async_get_stations_in_radius(
            latitude, longitude, MAX_SEARCH_RADIUS_KM
        )
        candidates = sorted(
            (
                (self._distance_km(raw, latitude, longitude), raw)
                for raw in raw_stations
                if raw.get("code_station")
            ),
            key=lambda item: (item[0], str(item[1].get("libelle_station"))),
        )

        return await self._async_with_data(measurement_type, candidates, limit)

    # --- search by name ---------------------------------------------------------

    async def async_load_cache(self) -> None:
        """Load the cached national station list once per catalog instance."""
        if self._cache_loaded:
            return

        cached = await self._store.async_load()
        self._cache_loaded = True

        if not cached:
            return

        stations = cached.get("stations")
        if isinstance(stations, list):
            self._stations = [item for item in stations if isinstance(item, dict)]

        raw_loaded_at = cached.get("loaded_at")
        if isinstance(raw_loaded_at, str):
            try:
                loaded_at = datetime.fromisoformat(raw_loaded_at)
            except ValueError:
                return

            self._loaded_at = (
                loaded_at if loaded_at.tzinfo else loaded_at.replace(tzinfo=UTC)
            )

    def _cache_is_fresh(self) -> bool:
        """Return whether the cached national list is still fresh."""
        if self._loaded_at is None or not self._stations:
            return False

        return datetime.now(UTC) - self._loaded_at < timedelta(
            hours=CATALOG_CACHE_HOURS
        )

    async def _async_national_list(self) -> list[dict[str, Any]]:
        """Return the stations in service, from the cache or downloaded.

        A failed download keeps an older cached list: stations rarely change,
        so a stale list beats none.
        """
        await self.async_load_cache()

        if not self._cache_is_fresh():
            try:
                stations = await self._client.async_get_all_stations()
            except HubeauError as err:
                if not self._stations:
                    raise

                _LOGGER.warning(
                    "Could not refresh the Hub'Eau station list, using the "
                    "cached one: %s",
                    err,
                )
            else:
                self._stations = stations
                self._loaded_at = datetime.now(UTC)
                await self._store.async_save(
                    {
                        "loaded_at": self._loaded_at.isoformat(),
                        "stations": self._stations,
                    }
                )

        return self._stations

    async def async_search_stations(
        self,
        measurement_type: HydroMeasurementType,
        query: str,
        *,
        latitude: float,
        longitude: float,
        limit: int,
    ) -> list[HydroStation]:
        """Return up to `limit` stations matching a name that deliver data.

        Matches station name, river, commune or station code, ignoring case
        and accents; the nearest matches are checked for data. The call has a
        time budget (see SEARCH_BUDGET_SECONDS).
        """
        if measurement_type not in HYDRO_TO_HUBEAU_GRANDEUR:
            return []

        needle = _normalise(query.strip())

        if not needle:
            return []

        try:
            async with asyncio.timeout(SEARCH_BUDGET_SECONDS):
                return await self._async_search(
                    measurement_type, needle, latitude, longitude, limit
                )
        except TimeoutError as err:
            raise HubeauConnectionError(
                f"Hub'Eau did not answer within {SEARCH_BUDGET_SECONDS} seconds"
            ) from err

    async def _async_search(
        self,
        measurement_type: HydroMeasurementType,
        needle: str,
        latitude: float,
        longitude: float,
        limit: int,
    ) -> list[HydroStation]:
        """Search the national list for a normalised needle (no time budget)."""
        matches = sorted(
            (
                (self._distance_km(raw, latitude, longitude), raw)
                for raw in await self._async_national_list()
                if raw.get("code_station") and needle in _normalise(_label(raw))
            ),
            key=lambda item: (item[0], str(item[1].get("libelle_station"))),
        )

        return await self._async_with_data(
            measurement_type, matches[: max(limit * 2, _MIN_SEARCH_CANDIDATES)], limit
        )
