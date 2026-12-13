"""HTTP client for Rijkswaterstaat's WaterWebservices (Netherlands)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientSession
from yarl import URL

from ...models import HydroMeasurementType
from ..base import ProviderError
from .const import (
    BASE_URL,
    COMPARTMENT,
    PATH_CATALOG,
    PATH_LATEST,
    PATH_SERIES,
    QUANTITY_BY_TYPE,
    REQUEST_RETRIES,
    REQUEST_TIMEOUT_SECONDS,
    REQUEST_UNIT_BY_TYPE,
    RETRY_DELAY_SECONDS,
)

# No version on purpose: it would go stale.
USER_AGENT = "Home Assistant Hydro Monitor"


class RwsError(ProviderError):
    """Base exception for Rijkswaterstaat API errors."""


class RwsConnectionError(RwsError):
    """Raised when the service cannot be reached or answers a server error."""

    def __init__(self, message: str, status: int | None = None) -> None:
        """Initialize the error; `status` is the HTTP status, if there was one."""
        super().__init__(message)
        self.status = status


class RwsResponseError(RwsError):
    """Raised when the service refuses the request or returns an unusable answer."""


def _metadata(measurement_type: HydroMeasurementType) -> dict[str, Any]:
    """Return the `AquoMetadata` that selects a quantity of surface water."""
    return {
        "Compartiment": {"Code": COMPARTMENT},
        "Grootheid": {"Code": QUANTITY_BY_TYPE[measurement_type]},
        "Eenheid": {"Code": REQUEST_UNIT_BY_TYPE[measurement_type]},
    }


def _time(moment: datetime) -> str:
    """Return a time the way the service reads it (with an offset)."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.000+00:00")


def _explain(body: Any) -> str:
    """Return the reason a service gives for a refused request (HTTP 400)."""
    if isinstance(body, dict):
        reasons = [str(value) for value in body.values() if isinstance(value, str)]

        if reasons:
            return "; ".join(reasons)

    return "the request was refused"


class RwsClient:
    """Fetch locations and observations from the WaterWebservices."""

    def __init__(
        self,
        session: ClientSession,
        *,
        retry_delay: float = RETRY_DELAY_SECONDS,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._retry_delay = retry_delay

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        """POST a JSON request and return the answer (None for "no content").

        A request that times out, fails with a server error or comes back as
        something other than JSON (a web page) is tried again, waiting twice as
        long each time. A request the service refuses (HTTP 400, with the reason
        in the body) or answers with `"Succesvol": false` is not: waiting will
        not change it.
        """
        last_error: RwsError | None = None
        url = URL(BASE_URL + path)

        for attempt in range(REQUEST_RETRIES + 1):
            if attempt:
                await asyncio.sleep(self._retry_delay * 2 ** (attempt - 1))

            try:
                async with self._session.post(
                    url,
                    json=body,
                    headers={
                        "Accept": "application/json",
                        "User-Agent": USER_AGENT,
                    },
                    timeout=REQUEST_TIMEOUT_SECONDS,
                ) as response:
                    if response.status == 204:
                        return None

                    if response.status == 400:
                        try:
                            reason = _explain(await response.json(content_type=None))
                        except ValueError:
                            reason = _explain(None)

                        raise RwsResponseError(f"HTTP 400: {reason}")

                    response.raise_for_status()
                    data = await response.json(content_type=None)
            except RwsResponseError:
                raise
            except ClientResponseError as err:
                error = RwsConnectionError(f"HTTP {err.status}: {err.message}", err.status)

                if not (err.status >= 500 or err.status == 429):
                    raise error from err

                last_error = error
                continue
            except (ClientError, TimeoutError) as err:
                last_error = RwsConnectionError(str(err) or type(err).__name__)
                continue
            except ValueError:
                last_error = RwsResponseError(
                    "The service answered with a web page instead of data"
                )
                continue

            if isinstance(data, dict) and data.get("Succesvol") is False:
                raise RwsResponseError(
                    str(data.get("Foutmelding") or "the service reports a failure")
                )

            return data

        assert last_error is not None
        raise last_error

    async def async_get_catalog(self) -> dict[str, Any]:
        """Return the catalogue: locations, quantities and which has which (1.7 MB)."""
        data = await self._post(
            PATH_CATALOG,
            {
                "CatalogusFilter": {
                    "Compartimenten": True,
                    "Grootheden": True,
                    "Eenheden": True,
                }
            },
        )

        if not (
            isinstance(data, dict)
            and isinstance(data.get("LocatieLijst"), list)
            and isinstance(data.get("AquoMetadataLijst"), list)
            and isinstance(data.get("AquoMetadataLocatieLijst"), list)
        ):
            raise RwsResponseError("The catalogue has no location or metadata list")

        return data

    async def async_get_latest(
        self,
        codes: list[str],
        measurement_types: list[HydroMeasurementType],
    ) -> list[dict[str, Any]]:
        """Return the groups of latest observations of some locations.

        A group is one combination (location, quantity, datum, instrument, ...)
        with its newest observation. A location has many old ones next to the
        current one. Asking for a single location is about 5 to 40 KB, for every
        water level 3.6 MB.
        """
        data = await self._post(
            PATH_LATEST,
            {
                "LocatieLijst": [{"Code": code} for code in codes],
                "AquoPlusWaarnemingMetadataLijst": [
                    {"AquoMetadata": _metadata(measurement_type)}
                    for measurement_type in measurement_types
                ],
            },
        )

        return self._groups(data)

    async def async_get_series(
        self,
        code: str,
        measurement_type: HydroMeasurementType,
        start: datetime,
        end: datetime,
    ) -> list[dict[str, Any]]:
        """Return the groups with the observations of a location in a period.

        10-minute steps: a day is about 80 KB, 31 days 2.4 MB. A combination
        without observations in the period answers "no content" (an empty list).
        """
        data = await self._post(
            PATH_SERIES,
            {
                "Locatie": {"Code": code},
                "AquoPlusWaarnemingMetadata": {
                    "AquoMetadata": _metadata(measurement_type)
                },
                "Periode": {
                    "Begindatumtijd": _time(start),
                    "Einddatumtijd": _time(end),
                },
            },
        )

        return self._groups(data)

    @staticmethod
    def _groups(data: Any) -> list[dict[str, Any]]:
        """Return the observation groups of an answer."""
        if data is None:
            return []

        if not isinstance(data, dict) or not isinstance(data.get("WaarnemingenLijst"), list):
            raise RwsResponseError("Response has no list of observations")

        return [group for group in data["WaarnemingenLijst"] if isinstance(group, dict)]
