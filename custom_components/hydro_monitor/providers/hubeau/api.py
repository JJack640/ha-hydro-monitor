"""HTTP client for Hub'Eau (hydrometry v2, piezometry v1)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession
from yarl import URL

from ..base import ProviderError
from .const import (
    BASE_URL,
    HISTORY_DAYS,
    HISTORY_TIMESTEP_MINUTES,
    MAX_CODES_PER_REQUEST,
    OBSERVATIONS_ENDPOINT,
    PROBE_WINDOW,
    REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
    STATION_FIELDS,
    STATIONS_ENDPOINT,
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

    async def _get_json(
        self,
        base_url: str,
        path: str,
        params: dict[str, str | int],
    ) -> dict[str, Any]:
        """GET a path and return the JSON object.

        HTTP 206 (more pages follow) is a success. A request that times out or
        fails with a server error is tried once more; a client error is not.
        """
        last_error: Exception | None = None

        for attempt in range(REQUEST_RETRIES + 1):
            if attempt:
                await asyncio.sleep(self._retry_delay)

            try:
                async with self._session.get(
                    URL(f"{base_url}/{path}"),
                    params=params,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=REQUEST_TIMEOUT_SECONDS,
                ) as response:
                    response.raise_for_status()
                    data = await response.json(content_type=None)
            except ClientResponseError as err:
                if err.status < 500 and err.status != 429:
                    raise HubeauConnectionError(
                        f"HTTP {err.status}: {err.message}"
                    ) from err

                last_error = err
                continue
            except (ClientError, TimeoutError) as err:
                last_error = err
                continue
            except ValueError as err:
                raise HubeauResponseError("Invalid JSON") from err

            if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                raise HubeauResponseError("Response has no data list")

            return data

        raise HubeauConnectionError(str(last_error)) from last_error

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
