"""HTTP client for Hub'Eau (hydrometry v2, piezometry v1)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession
from yarl import URL

from ..base import ProviderError
from .const import (
    BASE_URL,
    BULK_REQUEST_RETRIES,
    BULK_REQUEST_TIMEOUT_SECONDS,
    FRANCE_TILES,
    GROUNDWATER_PROBE_WINDOW,
    GROUNDWATER_SERIES_ROWS,
    GROUNDWATER_STATION_FIELDS,
    HISTORY_DAYS,
    HISTORY_TIMESTEP_MINUTES,
    MAX_CODES_PER_REQUEST,
    MAX_GROUNDWATER_CODES_PER_REQUEST,
    MAX_PARALLEL_REQUESTS,
    MAX_TILE_SPLITS,
    OBSERVATIONS_DAILY_ENDPOINT,
    OBSERVATIONS_ENDPOINT,
    PIEZOMETRY_BASE_URL,
    PIEZOMETRY_SERIES_ENDPOINT,
    PIEZOMETRY_STATIONS_ENDPOINT,
    PROBE_WINDOW,
    RECENT_HOURS,
    RECENT_ROWS,
    REFERENCE_TIMEOUT_SECONDS,
    REFERENCE_YEARS,
    REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
    STATION_FIELDS,
    STATIONS_ENDPOINT,
    VIGICRUES_URL,
)

# No version on purpose: it would go stale.
USER_AGENT = "Home Assistant Hydro Monitor"

# One page holds the whole national list (4213 stations) and a station query.
_PAGE_SIZE = 5000
# observations_tr allows 20000 rows per page; the probe asks for at most the
# rows of one window of all requested stations.
_OBSERVATION_PAGE_SIZE = 20000
_MAX_PAGES = 20


class HubeauError(ProviderError):
    """Base exception for Hub'Eau API errors."""


class HubeauConnectionError(HubeauError):
    """Raised when Hub'Eau cannot be reached or answers an error."""


class HubeauResponseError(HubeauError):
    """Raised when Hub'Eau returns an unusable response."""


async def _gather[T](
    awaitables: Iterable[Awaitable[T]], limit: int = MAX_PARALLEL_REQUESTS
) -> list[T]:
    """Run awaitables with at most `limit` at a time; stop all on the first error."""
    semaphore = asyncio.Semaphore(limit)

    async def run(awaitable: Awaitable[T]) -> T:
        async with semaphore:
            return await awaitable

    tasks = [asyncio.ensure_future(run(awaitable)) for awaitable in awaitables]

    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        raise


def _iso(moment: datetime) -> str:
    """Format a time the way the API wants it (UTC, seconds)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class HubeauClient:
    """Fetch stations and observations from Hub'Eau."""

    def __init__(
        self,
        session: ClientSession,
        *,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._retry_delay = retry_delay

    async def _request_json(
        self,
        url: str,
        params: dict[str, str | int],
        *,
        timeout: float,
        retries: int,
    ) -> Any:
        """GET a URL and return its parsed JSON.

        HTTP 206 (more pages follow) is a success. A request that times out,
        fails with a server error or comes back as something other than JSON (a
        web page, as happened for a day on 2026-11-18) is tried again, waiting
        twice as long each time; a client error is not.
        """
        last_error: Exception | None = None

        for attempt in range(retries + 1):
            if attempt:
                await asyncio.sleep(self._retry_delay * 2 ** (attempt - 1))

            try:
                async with self._session.get(
                    URL(url),
                    params=params,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=timeout,
                ) as response:
                    response.raise_for_status()
                    return await response.json(content_type=None)
            except ClientResponseError as err:
                if err.status < 500 and err.status != 429:
                    raise HubeauConnectionError(
                        f"HTTP {err.status}: {err.message}"
                    ) from err

                last_error = HubeauConnectionError(f"HTTP {err.status}: {err.message}")
            except (ClientError, TimeoutError) as err:
                last_error = HubeauConnectionError(str(err) or type(err).__name__)
            except ValueError:
                last_error = HubeauResponseError(
                    "Hub'Eau answered with a web page instead of data"
                )

        assert last_error is not None
        raise last_error

    async def _get_json(
        self,
        base_url: str,
        path: str,
        params: dict[str, str | int],
        *,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
        retries: int = REQUEST_RETRIES,
    ) -> dict[str, Any]:
        """GET an endpoint and return the JSON object with its `data` list."""
        data = await self._request_json(
            f"{base_url}/{path}", params, timeout=timeout, retries=retries
        )

        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise HubeauResponseError("Response has no data list")

        return data

    async def _get_all_pages(
        self,
        base_url: str,
        path: str,
        params: dict[str, str | int],
    ) -> list[dict[str, Any]]:
        """GET every page of a listing (the response names the next page)."""
        rows: list[dict[str, Any]] = []

        for page in range(1, _MAX_PAGES + 1):
            data = await self._get_json(base_url, path, {**params, "page": page})
            rows.extend(item for item in data["data"] if isinstance(item, dict))

            if not data.get("next"):
                break

        return rows

    # --- stations -------------------------------------------------------------

    async def async_get_stations_in_radius(
        self, latitude: float, longitude: float, distance_km: float
    ) -> list[dict[str, Any]]:
        """Return the stations in service within a radius of a point."""
        return await self._get_all_pages(
            BASE_URL,
            STATIONS_ENDPOINT,
            {
                "latitude": latitude,
                "longitude": longitude,
                "distance": distance_km,
                "en_service": 1,
                "size": _PAGE_SIZE,
                "format": "json",
                "fields": ",".join(STATION_FIELDS),
            },
        )

    async def async_get_all_stations(self) -> list[dict[str, Any]]:
        """Return every station in service (one page, about 1.2 MB)."""
        return await self._get_all_pages(
            BASE_URL,
            STATIONS_ENDPOINT,
            {
                "en_service": 1,
                "size": _PAGE_SIZE,
                "format": "json",
                "fields": ",".join(STATION_FIELDS),
            },
        )

    async def async_get_station(self, code_station: str) -> dict[str, Any]:
        """Return one station."""
        data = await self._get_json(
            BASE_URL,
            STATIONS_ENDPOINT,
            {
                "code_station": code_station,
                "size": 1,
                "format": "json",
                "fields": ",".join(STATION_FIELDS),
            },
        )
        stations = [item for item in data["data"] if isinstance(item, dict)]

        if not stations:
            raise HubeauResponseError(f"Station {code_station} not found")

        return stations[0]

    # --- which stations deliver data -------------------------------------------

    async def async_get_active_stations_in_radius(
        self,
        latitude: float,
        longitude: float,
        distance_km: float,
        grandeur: str,
    ) -> set[str]:
        """Return the stations in an area that reported a quantity recently."""
        data = await self._get_json(
            BASE_URL,
            OBSERVATIONS_ENDPOINT,
            {
                "latitude": latitude,
                "longitude": longitude,
                "distance": distance_km,
                "grandeur_hydro": grandeur,
                "date_debut_obs": _iso(datetime.now(UTC) - PROBE_WINDOW),
                "size": _OBSERVATION_PAGE_SIZE,
                "fields": "code_station",
            },
        )

        return {row["code_station"] for row in data["data"] if "code_station" in row}

    async def async_get_active_stations(
        self, code_stations: list[str], grandeur: str
    ) -> set[str]:
        """Return which of the given stations reported a quantity recently.

        One request asks for up to `MAX_CODES_PER_REQUEST` stations (the URL
        length is limited); longer lists are split.
        """
        active: set[str] = set()

        for start in range(0, len(code_stations), MAX_CODES_PER_REQUEST):
            chunk = code_stations[start : start + MAX_CODES_PER_REQUEST]
            data = await self._get_json(
                BASE_URL,
                OBSERVATIONS_ENDPOINT,
                {
                    "code_entite": ",".join(chunk),
                    "grandeur_hydro": grandeur,
                    "date_debut_obs": _iso(datetime.now(UTC) - PROBE_WINDOW),
                    "size": _OBSERVATION_PAGE_SIZE,
                    "fields": "code_station",
                },
            )
            active.update(
                row["code_station"] for row in data["data"] if "code_station" in row
            )

        return active

    # --- observations -----------------------------------------------------------

    async def async_get_latest(
        self, code_station: str, grandeur: str
    ) -> dict[str, Any] | None:
        """Return the newest observation of a station, or None if there is none."""
        data = await self._get_json(
            BASE_URL,
            OBSERVATIONS_ENDPOINT,
            {
                "code_entite": code_station,
                "grandeur_hydro": grandeur,
                "size": 1,
                "sort": "desc",
                "fields": (
                    "code_station,date_obs,resultat_obs,libelle_qualification_obs"
                ),
            },
        )
        rows = [row for row in data["data"] if isinstance(row, dict)]

        return rows[0] if rows else None

    async def async_get_recent(
        self, code_station: str, grandeur: str
    ) -> list[dict[str, Any]]:
        """Return the observations of the last hours, newest first.

        The station's own pace (no hourly thinning), so the newest row is the
        value and the last hour gives the 1-hour trend. A station silent for
        longer is asked for its newest observation, whatever its age.
        """
        data = await self._get_json(
            BASE_URL,
            OBSERVATIONS_ENDPOINT,
            {
                "code_entite": code_station,
                "grandeur_hydro": grandeur,
                "date_debut_obs": _iso(datetime.now(UTC) - timedelta(hours=RECENT_HOURS)),
                "size": RECENT_ROWS,
                "sort": "desc",
                "fields": (
                    "code_station,date_obs,resultat_obs,libelle_qualification_obs"
                ),
            },
        )
        rows = [row for row in data["data"] if isinstance(row, dict)]

        if rows:
            return rows

        latest = await self.async_get_latest(code_station, grandeur)

        return [latest] if latest else []

    async def async_get_daily_series(
        self, code_station: str, grandeur_elab: str
    ) -> list[dict[str, Any]]:
        """Return the daily values of the last 30 years (`obs_elab`).

        One request: 30 years are ~11 000 rows, below the 20 000 of a page (the
        API refuses to page beyond that). Each row carries its validation status
        and qualification.
        """
        today = datetime.now(UTC).date()
        data = await self._get_json(
            BASE_URL,
            OBSERVATIONS_DAILY_ENDPOINT,
            {
                "code_entite": code_station,
                "grandeur_hydro_elab": grandeur_elab,
                "date_debut_obs_elab": today.replace(
                    year=today.year - REFERENCE_YEARS, day=min(today.day, 28)
                ).isoformat(),
                "size": _OBSERVATION_PAGE_SIZE,
                "fields": (
                    "date_obs_elab,resultat_obs_elab,code_statut,code_qualification"
                ),
            },
            timeout=REFERENCE_TIMEOUT_SECONDS,
            retries=REQUEST_RETRIES,
        )

        return [row for row in data["data"] if isinstance(row, dict)]

    async def async_get_vigicrues_recent(
        self, code_station: str, grandeur: str
    ) -> list[dict[str, Any]]:
        """Return the last hours from Vigicrues, newest first, in Hub'Eau's shape.

        The fallback for when Hub'Eau does not answer: Vigicrues publishes the
        same measurements. Its series come as `[epoch milliseconds, value]` in
        metres and cubic metres per second; they are returned like Hub'Eau's own
        rows (`date_obs`, `resultat_obs` in millimetres and litres per second) so
        that mapping and trends stay the same.
        """
        data = await self._request_json(
            VIGICRUES_URL,
            {
                "CdStationHydro": code_station,
                "GrdSerie": grandeur,
                "FormatSortie": "simple",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
            retries=REQUEST_RETRIES,
        )
        series = data.get("Serie") if isinstance(data, dict) else None
        points = series.get("ObssHydro") if isinstance(series, dict) else None

        if not isinstance(points, list):
            raise HubeauResponseError("Vigicrues answer has no series")

        oldest = datetime.now(UTC) - timedelta(hours=RECENT_HOURS)
        rows: list[dict[str, Any]] = []

        for point in points:
            if (
                not isinstance(point, list | tuple)
                or len(point) != 2
                or not isinstance(point[0], int | float)
                or not isinstance(point[1], int | float)
                or isinstance(point[1], bool)
            ):
                continue

            moment = datetime.fromtimestamp(point[0] / 1000, UTC)

            if moment >= oldest:
                rows.append(
                    {
                        "date_obs": _iso(moment),
                        "resultat_obs": round(point[1] * 1000, 3),
                        "libelle_qualification_obs": None,
                    }
                )

        rows.sort(key=lambda row: row["date_obs"], reverse=True)

        return rows

    async def async_get_history(
        self, code_station: str, grandeur: str
    ) -> list[dict[str, Any]]:
        """Return the last `HISTORY_DAYS` as one value per hour."""
        data = await self._get_json(
            BASE_URL,
            OBSERVATIONS_ENDPOINT,
            {
                "code_entite": code_station,
                "grandeur_hydro": grandeur,
                "date_debut_obs": _iso(datetime.now(UTC) - timedelta(days=HISTORY_DAYS)),
                "timestep": HISTORY_TIMESTEP_MINUTES,
                "size": 2000,
                "fields": "code_station,date_obs,resultat_obs",
            },
        )

        return [row for row in data["data"] if isinstance(row, dict)]

    # --- groundwater (piezometry) -------------------------------------------------

    async def async_get_active_groundwater_stations(
        self, bbox: tuple[float, float, float, float], _splits: int = 0
    ) -> dict[str, tuple[float, float]]:
        """Return the groundwater stations of an area with a real-time series.

        `bbox` is (min longitude, min latitude, max longitude, max latitude).
        The answer maps each station that delivered a value in the last day to
        its (latitude, longitude): the series rows carry the position, so the
        nearest stations are known without listing the (mostly archived)
        stations of the area. The API does not page past 20000 rows; an area
        with more is split into four and the parts are merged.
        """
        data = await self._get_json(
            PIEZOMETRY_BASE_URL,
            PIEZOMETRY_SERIES_ENDPOINT,
            {
                "bbox": ",".join(str(part) for part in bbox),
                "date_debut_mesure": _iso(
                    datetime.now(UTC) - GROUNDWATER_PROBE_WINDOW
                ),
                "size": _OBSERVATION_PAGE_SIZE,
                "fields": "code_bss,latitude,longitude",
            },
            timeout=BULK_REQUEST_TIMEOUT_SECONDS,
            retries=BULK_REQUEST_RETRIES,
        )

        if data.get("next") and _splits < MAX_TILE_SPLITS:
            min_lon, min_lat, max_lon, max_lat = bbox
            mid_lon = round((min_lon + max_lon) / 2, 4)
            mid_lat = round((min_lat + max_lat) / 2, 4)
            parts = await _gather(
                self.async_get_active_groundwater_stations(part, _splits + 1)
                for part in (
                    (min_lon, min_lat, mid_lon, mid_lat),
                    (mid_lon, min_lat, max_lon, mid_lat),
                    (min_lon, mid_lat, mid_lon, max_lat),
                    (mid_lon, mid_lat, max_lon, max_lat),
                )
            )

            return {code: position for part in parts for code, position in part.items()}

        stations: dict[str, tuple[float, float]] = {}

        for row in data["data"]:
            if not isinstance(row, dict):
                continue

            code = row.get("code_bss")
            latitude = row.get("latitude")
            longitude = row.get("longitude")

            if (
                isinstance(code, str)
                and isinstance(latitude, int | float)
                and isinstance(longitude, int | float)
            ):
                stations.setdefault(code, (float(latitude), float(longitude)))

        return stations

    async def async_get_groundwater_stations(
        self, codes: list[str]
    ) -> list[dict[str, Any]]:
        """Return the groundwater stations with the given codes."""
        chunks = [
            codes[start : start + MAX_GROUNDWATER_CODES_PER_REQUEST]
            for start in range(0, len(codes), MAX_GROUNDWATER_CODES_PER_REQUEST)
        ]
        answers = await _gather(
            self._get_json(
                PIEZOMETRY_BASE_URL,
                PIEZOMETRY_STATIONS_ENDPOINT,
                {
                    "code_bss": ",".join(chunk),
                    "size": len(chunk),
                    "format": "json",
                    "fields": ",".join(GROUNDWATER_STATION_FIELDS),
                },
                timeout=BULK_REQUEST_TIMEOUT_SECONDS,
                retries=BULK_REQUEST_RETRIES,
            )
            for chunk in chunks
        )

        return [
            item for data in answers for item in data["data"] if isinstance(item, dict)
        ]

    async def async_get_all_groundwater_stations(self) -> list[dict[str, Any]]:
        """Return every groundwater station with a real-time series.

        About 1800 stations: 24 area requests for the codes, then their
        details 50 at a time (a few seconds in all, about 0.5 MB). Meant to be
        cached.
        """
        areas = await _gather(
            self.async_get_active_groundwater_stations(tile) for tile in FRANCE_TILES
        )
        codes = sorted({code for area in areas for code in area})

        return await self.async_get_groundwater_stations(codes)

    async def async_get_groundwater_station(self, code_bss: str) -> dict[str, Any]:
        """Return one groundwater station."""
        stations = await self.async_get_groundwater_stations([code_bss])

        if not stations:
            raise HubeauResponseError(f"Station {code_bss} not found")

        return stations[0]

    async def async_get_groundwater_series(self, code_bss: str) -> list[dict[str, Any]]:
        """Return the newest hourly levels of a groundwater station, newest first."""
        data = await self._get_json(
            PIEZOMETRY_BASE_URL,
            PIEZOMETRY_SERIES_ENDPOINT,
            {
                "code_bss": code_bss,
                "sort": "desc",
                "size": GROUNDWATER_SERIES_ROWS,
                "fields": "date_mesure,niveau_eau_ngf",
            },
        )

        return [row for row in data["data"] if isinstance(row, dict)]
