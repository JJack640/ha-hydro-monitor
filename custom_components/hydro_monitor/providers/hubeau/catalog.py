"""Hub'Eau station catalog: nearby stations and search by name."""

from __future__ import annotations

import asyncio
import logging
import math
import unicodedata
from collections.abc import Awaitable, Callable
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
    HUBEAU_MEASUREMENT_TYPES,
    HYDRO_TO_HUBEAU_GRANDEUR,
    MAX_CODES_PER_REQUEST,
    MAX_SEARCH_RADIUS_KM,
    NEARBY_BUDGET_SECONDS,
    GROUNDWATER_SEARCH_BUDGET_SECONDS,
    SEARCH_BUDGET_SECONDS,
)
from .mapper import groundwater_station_from_hubeau, station_from_hubeau

_LOGGER = logging.getLogger(__name__)

_STORAGE_VERSION: Final = 1
_STORAGE_KEY: Final = f"{DOMAIN}.hubeau_catalog"
_GROUNDWATER_STORAGE_KEY: Final = f"{DOMAIN}.hubeau_groundwater_catalog"

# A search checks at most this many matches for data; a match list longer than
# the dropdown needs would only cost requests.
_MIN_SEARCH_CANDIDATES: Final = 100


def _normalise(text: str) -> str:
    """Lower-case and strip accents, so "Saone" finds "Saône"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())

    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _bbox(
    latitude: float, longitude: float, radius_km: float
) -> tuple[float, float, float, float]:
    """Return (min lon, min lat, max lon, max lat) around a point.

    A degree of latitude is 111 km; a degree of longitude shrinks with the
    cosine of the latitude (the cosine is kept off zero near the poles).
    """
    delta_lat = radius_km / 111.0
    delta_lon = radius_km / (111.0 * max(math.cos(math.radians(latitude)), 0.01))

    return (
        round(longitude - delta_lon, 4),
        round(latitude - delta_lat, 4),
        round(longitude + delta_lon, 4),
        round(latitude + delta_lat, 4),
    )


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


def _groundwater_label(raw: dict[str, Any]) -> str:
    """Return the text a groundwater name search looks in."""
    parts = [
        str(raw.get(key) or "") for key in ("libelle_pe", "nom_commune", "code_bss")
    ]
    aquifers = raw.get("noms_masse_eau_edl")

    if isinstance(aquifers, list):
        parts.extend(item for item in aquifers if isinstance(item, str))

    return " ".join(parts)


class _StationCache:
    """A list of raw stations kept in Home Assistant's storage.

    Loaded from storage once, refreshed after CATALOG_CACHE_HOURS.
    """

    def __init__(self, store: Store[dict[str, Any]]) -> None:
        """Initialize an empty cache."""
        self.store = store
        self.stations: list[dict[str, Any]] = []
        self.loaded_at: datetime | None = None
        self._loaded = False

    async def async_load(self) -> None:
        """Load the stored list once per catalog instance."""
        if self._loaded:
            return

        cached = await self.store.async_load()
        self._loaded = True

        if not cached:
            return

        stations = cached.get("stations")
        if isinstance(stations, list):
            self.stations = [item for item in stations if isinstance(item, dict)]

        raw_loaded_at = cached.get("loaded_at")
        if isinstance(raw_loaded_at, str):
            try:
                loaded_at = datetime.fromisoformat(raw_loaded_at)
            except ValueError:
                return

            self.loaded_at = (
                loaded_at if loaded_at.tzinfo else loaded_at.replace(tzinfo=UTC)
            )

    def is_fresh(self) -> bool:
        """Return whether the list is recent enough."""
        if self.loaded_at is None or not self.stations:
            return False

        return datetime.now(UTC) - self.loaded_at < timedelta(
            hours=CATALOG_CACHE_HOURS
        )

    async def async_replace(self, stations: list[dict[str, Any]]) -> None:
        """Keep a freshly downloaded list and store it."""
        self.stations = stations
        self.loaded_at = datetime.now(UTC)
        await self.store.async_save(
            {"loaded_at": self.loaded_at.isoformat(), "stations": stations}
        )

    async def async_get(
        self,
        download: Callable[[], Awaitable[list[dict[str, Any]]]],
        what: str,
    ) -> list[dict[str, Any]]:
        """Return the list, from the cache or downloaded.

        A failed download keeps an older cached list: stations rarely change,
        so a stale list beats none.
        """
        await self.async_load()

        if not self.is_fresh():
            try:
                stations = await download()
            except HubeauError as err:
                if not self.stations:
                    raise

                _LOGGER.warning(
                    "Could not refresh the Hub'Eau %s list, using the cached one: %s",
                    what,
                    err,
                )
            else:
                await self.async_replace(stations)

        return self.stations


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
        self._hydro_cache = _StationCache(Store(hass, _STORAGE_VERSION, _STORAGE_KEY))
        self._groundwater_cache = _StationCache(
            Store(hass, _STORAGE_VERSION, _GROUNDWATER_STORAGE_KEY)
        )

    # --- helpers ----------------------------------------------------------------

    @staticmethod
    def _distance_km(raw: dict[str, Any], latitude: float, longitude: float) -> float:
        """Return the distance of a raw station from a point."""
        # Hydrometry stations name their position latitude_station /
        # longitude_station, groundwater stations y / x.
        station_lat = raw.get("latitude_station", raw.get("y"))
        station_lon = raw.get("longitude_station", raw.get("x"))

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
        if measurement_type not in HUBEAU_MEASUREMENT_TYPES:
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
        if measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL:
            return await self._async_nearby_groundwater(latitude, longitude, limit)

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

    async def _async_nearby_groundwater(
        self, latitude: float, longitude: float, limit: int | None
    ) -> list[HydroStation]:
        """Return the nearest groundwater stations with a real-time series.

        One request lists the stations of the area that delivered a value in
        the last day (with their position); a second one loads the details of
        the nearest ones. Far from France the first answer is empty.
        """
        active = await self._client.async_get_active_groundwater_stations(
            _bbox(latitude, longitude, MAX_SEARCH_RADIUS_KM)
        )
        nearest = sorted(
            (
                (
                    round(distance(latitude, longitude, *position) / 1000, 1),
                    code,
                )
                for code, position in active.items()
            )
        )
        nearest = [
            (distance_km, code)
            for distance_km, code in nearest
            if distance_km <= MAX_SEARCH_RADIUS_KM
        ]

        if limit is not None:
            nearest = nearest[:limit]

        details = {
            raw["code_bss"]: raw
            for raw in await self._client.async_get_groundwater_stations(
                [code for _distance, code in nearest]
            )
            if raw.get("code_bss")
        }

        return [
            groundwater_station_from_hubeau(details[code], distance_km)
            for distance_km, code in nearest
            if code in details
        ]

    # --- search by name ---------------------------------------------------------

    async def _async_national_list(self) -> list[dict[str, Any]]:
        """Return the hydrometry stations in service (cached, 24 hours)."""
        return await self._hydro_cache.async_get(
            self._client.async_get_all_stations, "station"
        )

    async def _async_national_groundwater_list(self) -> list[dict[str, Any]]:
        """Return the groundwater stations with real-time data (cached, 24 hours)."""
        return await self._groundwater_cache.async_get(
            self._client.async_get_all_groundwater_stations, "groundwater station"
        )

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
        time budget (see SEARCH_BUDGET_SECONDS). Groundwater matches station
        name, commune, aquifer or code among the ~1800 stations with real-time
        data (the API itself has no name search).
        """
        if measurement_type not in HUBEAU_MEASUREMENT_TYPES:
            return []

        needle = _normalise(query.strip())

        if not needle:
            return []

        budget = (
            GROUNDWATER_SEARCH_BUDGET_SECONDS
            if measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL
            else SEARCH_BUDGET_SECONDS
        )

        try:
            async with asyncio.timeout(budget):
                return await self._async_search(
                    measurement_type, needle, latitude, longitude, limit
                )
        except TimeoutError as err:
            raise HubeauConnectionError(
                f"Hub'Eau did not answer within {budget} seconds"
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
        if measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL:
            return [
                groundwater_station_from_hubeau(raw, distance_km)
                for distance_km, raw in sorted(
                    (
                        (self._distance_km(raw, latitude, longitude), raw)
                        for raw in await self._async_national_groundwater_list()
                        if raw.get("code_bss")
                        and needle in _normalise(_groundwater_label(raw))
                    ),
                    key=lambda item: (item[0], str(item[1].get("libelle_pe"))),
                )[:limit]
            ]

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
