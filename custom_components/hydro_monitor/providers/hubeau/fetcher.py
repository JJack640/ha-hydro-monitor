"""Fetch and assemble the current Hub'Eau observation for one station."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ...models import HydroMeasurementType, HydroObservation, HydroStation
from .api import HubeauClient, HubeauConnectionError, HubeauError
from .const import (
    HISTORY_BUDGET_SECONDS,
    HISTORY_REFRESH,
    HYDRO_TO_HUBEAU_GRANDEUR,
    UPDATE_BUDGET_SECONDS,
)
from .mapper import groundwater_observation_from_hubeau, observation_from_hubeau

_LOGGER = logging.getLogger(__name__)


class HubeauObservationFetcher:
    """Produces the Hub'Eau observation for one hydrometry station and type.

    Each update asks for the observations of the last hours (a tiny request,
    the primary data: the newest is the value, the last hour gives the 1-hour
    trend). The 27-day hourly history that gives trends and extremes changes
    slowly, so it is refreshed every few hours and the last one is kept when a
    refresh fails.
    """

    def __init__(
        self,
        client: HubeauClient,
        station: HydroStation,
        measurement_type: HydroMeasurementType,
    ) -> None:
        """Initialize the fetcher."""
        self.client = client
        self.station = station
        self.measurement_type = measurement_type
        self._grandeur = HYDRO_TO_HUBEAU_GRANDEUR[measurement_type]
        self._history: list[dict[str, Any]] = []
        self._history_loaded_at: float | None = None

    def _history_is_fresh(self) -> bool:
        """Return whether the cached history is recent enough."""
        return (
            self._history_loaded_at is not None
            and time.monotonic() - self._history_loaded_at
            < HISTORY_REFRESH.total_seconds()
        )

    async def async_update(self) -> HydroObservation:
        """Fetch and map the latest Hub'Eau observation.

        Raises HubeauError when the newest observations cannot be fetched.
        """
        try:
            async with asyncio.timeout(UPDATE_BUDGET_SECONDS):
                recent = await self.client.async_get_recent(
                    self.station.station_id, self._grandeur
                )
        except TimeoutError as err:
            raise HubeauConnectionError(
                f"Hub'Eau did not answer within {UPDATE_BUDGET_SECONDS} seconds"
            ) from err

        if not self._history_is_fresh():
            try:
                async with asyncio.timeout(HISTORY_BUDGET_SECONDS):
                    self._history = await self.client.async_get_history(
                        self.station.station_id, self._grandeur
                    )
            except (HubeauError, TimeoutError) as err:
                _LOGGER.warning(
                    "Could not refresh the Hub'Eau history of %s (%s): %s",
                    self.station.station_id,
                    self.measurement_type.value,
                    str(err) or "timeout",
                )
            else:
                self._history_loaded_at = time.monotonic()

        return observation_from_hubeau(self.measurement_type, self._history, recent)


class HubeauGroundwaterFetcher:
    """Produces the Hub'Eau observation for one groundwater station.

    One request returns the last ~33 days of hourly levels: the newest gives
    the value, the whole series the trends and extremes. A failed request
    raises `HubeauError` (there is no extra data to fall back on).
    """

    def __init__(self, client: HubeauClient, station: HydroStation) -> None:
        """Initialize the fetcher."""
        self.client = client
        self.station = station
        self.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL

    async def async_update(self) -> HydroObservation:
        """Fetch and map the groundwater series."""
        try:
            async with asyncio.timeout(UPDATE_BUDGET_SECONDS):
                series = await self.client.async_get_groundwater_series(
                    self.station.station_id
                )
        except TimeoutError as err:
            raise HubeauConnectionError(
                f"Hub'Eau did not answer within {UPDATE_BUDGET_SECONDS} seconds"
            ) from err

        return groundwater_observation_from_hubeau(
            series, self.station.elevation_ground
        )
