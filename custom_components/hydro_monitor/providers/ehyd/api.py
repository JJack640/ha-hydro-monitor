"""HTTP client for the Austrian hydrographic OGC API (eHYD, BMLUK)."""

from __future__ import annotations

import asyncio
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession
from yarl import URL

from ..base import ProviderError
from .const import (
    BASE_URL,
    DIAGRAM_BASE_URL,
    REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
)

# No version on purpose: it would go stale.
USER_AGENT = "Home Assistant Hydro Monitor"

# Answers that mean "this service does not know the filter": the client then
# reads the whole (small) collection and picks the station itself.
_FILTER_REFUSED = frozenset({400, 501})


class EhydError(ProviderError):
    """Base exception for eHYD API errors."""


class EhydConnectionError(EhydError):
    """Raised when the service cannot be reached or answers an error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error; `status` is the HTTP status, if there was one."""
        super().__init__(message)
        self.status = status


class EhydResponseError(EhydError):
    """Raised when the service returns an unusable response."""


class EhydClient:
    """Fetch stations and readings from the OGC API."""

    def __init__(
        self,
        session: ClientSession,
        *,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._retry_delay = retry_delay

    async def _get_json(self, url: URL, params: dict[str, str | int]) -> Any:
        """GET a JSON document (None for an empty body).

        A request that times out, fails with a server error or comes back as
        something other than JSON (a web page) is tried again, waiting twice as
        long each time; a client error is not.
        """
        last_error: EhydError | None = None

        for attempt in range(REQUEST_RETRIES + 1):
            if attempt:
                await asyncio.sleep(self._retry_delay * 2 ** (attempt - 1))

            try:
                async with self._session.get(
                    url,
                    params=params,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=REQUEST_TIMEOUT_SECONDS,
                ) as response:
                    response.raise_for_status()
                    return await response.json(content_type=None)
            except ClientResponseError as err:
                error = EhydConnectionError(
                    f"HTTP {err.status}: {err.message}", err.status
                )

                # 501 ("not implemented") will not pass by waiting: it is the
                # service refusing the filter, not a transient failure.
                transient = (err.status >= 500 and err.status != 501) or err.status == 429

                if not transient:
                    raise error from err

                last_error = error
            except (ClientError, TimeoutError) as err:
                last_error = EhydConnectionError(str(err) or type(err).__name__)
            except ValueError:
                last_error = EhydResponseError(
                    "The service answered with a web page instead of data"
                )

        assert last_error is not None
        raise last_error

    async def _get_features(
        self, collection: str, params: dict[str, str | int]
    ) -> list[dict[str, Any]]:
        """GET the rows of a collection."""
        data = await self._get_json(
            URL(f"{BASE_URL}/collections/{collection}/items"), {"f": "json", **params}
        )

        if not isinstance(data, dict) or not isinstance(data.get("features"), list):
            raise EhydResponseError("Response has no feature list")

        return [item for item in data["features"] if isinstance(item, dict)]

    async def async_get_diagram(self, kind: str, hzbnr: str) -> dict[str, Any] | None:
        """Return a station's diagram data (see `DIAGRAM_*` in const), or None.

        These are the website's own, undocumented endpoints: a history of 7 or 30
        days and the station's statistics. An unknown station (or nothing to
        show) answers with an empty body or `null` lists, which is None here.
        Only digits are accepted for the station number.
        """
        if not hzbnr.isdigit():
            raise EhydResponseError(f"Invalid station number: {hzbnr!r}")

        data = await self._get_json(URL(f"{DIAGRAM_BASE_URL}/{kind}"), {"hzbnr": hzbnr})

        if data is None:
            return None

        if not isinstance(data, dict):
            raise EhydResponseError("Diagram answer is not an object")

        return data

    async def async_get_stations(self, collection: str) -> list[dict[str, Any]]:
        """Return every row of a collection (the whole country, ~15 KB)."""
        return await self._get_features(collection, {})

    async def async_get_filtered(
        self, collection: str, hzbnr: str
    ) -> list[dict[str, Any]]:
        """Return the rows the service filters for one station number (no fallback).

        About 1 KB. Only digits are accepted, so nothing else reaches the filter.
        """
        if not hzbnr.isdigit():
            raise EhydResponseError(f"Invalid station number: {hzbnr!r}")

        return await self._get_features(
            collection, {"filter": f"hzbnr={hzbnr}", "filter-lang": "cql2-text"}
        )

    async def async_get_station(
        self, collection: str, hzbnr: str
    ) -> dict[str, Any] | None:
        """Return one row of a collection by station number, or None.

        Asks the service for just that row; if the service refuses the filter,
        the whole collection is read and searched.
        """
        try:
            rows = await self.async_get_filtered(collection, hzbnr)
        except EhydConnectionError as err:
            if err.status not in _FILTER_REFUSED:
                raise

            rows = await self.async_get_stations(collection)

        for row in rows:
            if str((row.get("properties") or {}).get("hzbnr")) == hzbnr:
                return row

        return None
