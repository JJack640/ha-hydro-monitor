"""Fetch and assemble the current Hub'Eau observation for one station."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from typing import Any

from ...models import HydroMeasurementType, HydroObservation, HydroStation
from .api import HubeauClient, HubeauConnectionError, HubeauError
from .const import (
    FALLBACK_BUDGET_SECONDS,
    FALLBACK_QUALITY,
    HISTORY_BUDGET_SECONDS,
    HISTORY_REFRESH,
    HYDRO_TO_HUBEAU_GRANDEUR,
    PRIMARY_BUDGET_SECONDS,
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
    refresh fails. When Hub'Eau does not answer, Vigicrues (the producer of the
    same measurements) fills in.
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
        self._using_fallback = False

    def _history_is_fresh(self) -> bool:
        """Return whether the cached history is recent enough."""
        return (
            self._history_loaded_at is not None
            and time.monotonic() - self._history_loaded_at
            < HISTORY_REFRESH.total_seconds()
        )

    async def _async_recent(self) -> tuple[list[dict[str, Any]], bool]:
        """Return the recent rows and whether they come from the fallback.

        Hub'Eau first; when it does not answer (after its retries, within its
        part of the update budget) Vigicrues publishes the same measurements.
        """
        try:
            async with asyncio.timeout(PRIMARY_BUDGET_SECONDS):
                return (
                    await self.client.async_get_recent(
                        self.station.station_id, self._grandeur
                    ),
                    False,
                )
        except (HubeauError, TimeoutError) as err:
            hubeau_error: HubeauError = (
                err
                if isinstance(err, HubeauError)
                else HubeauConnectionError(
                    f"Hub'Eau did not answer within {PRIMARY_BUDGET_SECONDS} seconds"
                )
            )

        try:
            async with asyncio.timeout(FALLBACK_BUDGET_SECONDS):
                rows = await self.client.async_get_vigicrues_recent(
                    self.station.station_id, self._grandeur
                )
        except (HubeauError, TimeoutError) as err:
            raise HubeauConnectionError(
                f"{hubeau_error}; the Vigicrues fallback failed too: {str(err) or 'timeout'}"
            ) from hubeau_error

        if not rows:
            raise HubeauConnectionError(
                f"{hubeau_error}; Vigicrues has no recent data for this station"
            ) from hubeau_error

        return rows, True

    async def async_update(self) -> HydroObservation:
        """Fetch and map the latest Hub'Eau observation.

        Raises HubeauError when neither Hub'Eau nor the Vigicrues fallback can
        give the newest observations.
        """
        recent, fallback = await self._async_recent()

        if fallback != self._using_fallback:
            self._using_fallback = fallback
            _LOGGER.log(
                logging.WARNING if fallback else logging.INFO,
                "%s (%s): %s",
                self.station.station_id,
                self.measurement_type.value,
                "Hub'Eau does not answer, taking the measurements from Vigicrues"
                if fallback
                else "Hub'Eau answers again",
            )

        if not fallback and not self._history_is_fresh():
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

        observation = observation_from_hubeau(
            self.measurement_type, self._history, recent
        )

        if fallback:
            return replace(observation, quality_flag=FALLBACK_QUALITY)

        return observation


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
