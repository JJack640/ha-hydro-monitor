"""Fetch and assemble the current Hub'Eau observation for one station."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any, Final

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ...const import DOMAIN
from ...models import (
    HydroMeasurementType,
    HydroObservation,
    HydroReference,
    HydroStation,
)
from ..reference import from_dict, to_dict
from .api import HubeauClient, HubeauConnectionError, HubeauError
from .const import (
    FALLBACK_BUDGET_SECONDS,
    FALLBACK_QUALITY,
    HISTORY_BUDGET_SECONDS,
    HISTORY_REFRESH,
    HYDRO_TO_HUBEAU_GRANDEUR,
    PRIMARY_BUDGET_SECONDS,
    REFERENCE_QUANTITIES,
    REFERENCE_REFRESH,
    REFERENCE_RETRY,
    UPDATE_BUDGET_SECONDS,
)
from .mapper import (
    groundwater_observation_from_hubeau,
    observation_from_hubeau,
    reference_from_hubeau,
)

_LOGGER = logging.getLogger(__name__)

_STORAGE_VERSION: Final = 1


class HubeauObservationFetcher:
    """Produces the Hub'Eau observation for one hydrometry station and type.

    Each update asks for the observations of the last hours (a tiny request,
    the primary data: the newest is the value, the last hour gives the 1-hour
    trend). The 27-day hourly history that gives trends and extremes changes
    slowly, so it is refreshed every few hours and the last one is kept when a
    refresh fails. When Hub'Eau does not answer, Vigicrues (the producer of the
    same measurements) fills in.

    The station's own history (30 years of daily values, which place the reading
    in context) is downloaded in the background, kept in Home Assistant's
    storage and refreshed monthly: nothing waits for it, and `on_data_ready` is
    called when it arrives. Without `hass` (tests) there is neither storage nor
    background task.
    """

    # Called when something new is ready that the next update would show.
    on_data_ready: Callable[[], None] | None = None

    def __init__(
        self,
        client: HubeauClient,
        station: HydroStation,
        measurement_type: HydroMeasurementType,
        hass: HomeAssistant | None = None,
    ) -> None:
        """Initialize the fetcher."""
        self.client = client
        self.station = station
        self.measurement_type = measurement_type
        self._hass = hass
        self._store: Store[dict[str, Any]] | None = (
            Store(
                hass,
                _STORAGE_VERSION,
                f"{DOMAIN}.hubeau_reference_{station.station_id}_{measurement_type.value}",
            )
            if hass is not None
            else None
        )
        self._reference: HydroReference | None = None
        self._reference_error: str | None = None
        self._reference_fetched_at: datetime | None = None
        self._reference_loaded = False
        self._reference_task: asyncio.Task[None] | None = None
        self._next_reference_try: float = 0.0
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

    # --- the station's own history ------------------------------------------------

    async def _async_load_stored_reference(self) -> None:
        """Read the reference kept from an earlier run (local, instant)."""
        if self._reference_loaded or self._store is None:
            return

        self._reference_loaded = True
        stored = await self._store.async_load()

        if not isinstance(stored, dict):
            return

        reference = stored.get("reference")
        self._reference = from_dict(reference) if isinstance(reference, dict) else None
        error = stored.get("error")
        self._reference_error = error if isinstance(error, str) else None

        try:
            fetched_at = datetime.fromisoformat(stored["fetched_at"])
        except (KeyError, TypeError, ValueError):
            return

        self._reference_fetched_at = (
            fetched_at if fetched_at.tzinfo else fetched_at.replace(tzinfo=UTC)
        )

    def _reference_is_due(self) -> bool:
        """Return whether the history should be (re)calculated now."""
        if self._reference_fetched_at is None:
            return True

        return datetime.now(UTC) - self._reference_fetched_at >= REFERENCE_REFRESH

    def _start_reference_refresh(self) -> None:
        """Start the background download if it is due and not already running."""
        if (
            self._hass is None
            or not self._reference_is_due()
            or time.monotonic() < self._next_reference_try
            or (self._reference_task is not None and not self._reference_task.done())
        ):
            return

        self._reference_task = self._hass.async_create_background_task(
            self._async_refresh_reference(),
            name=f"hydro_monitor hubeau reference {self.station.station_id}",
        )

    async def _async_refresh_reference(self) -> None:
        """Download the daily values and calculate the reference.

        A failed request keeps what there is and tries again after a while; a
        station that simply has no usable history is remembered as such until the
        next monthly refresh.
        """
        errors: list[str] = []
        reference: HydroReference | None = None

        try:
            for quantity in REFERENCE_QUANTITIES.get(self.measurement_type, ()):
                rows = await self.client.async_get_daily_series(
                    self.station.station_id, quantity
                )
                reference, error = reference_from_hubeau(
                    rows, self.measurement_type, quantity
                )

                if reference is not None:
                    break

                errors.append(error or "no history")
        except HubeauError as err:
            _LOGGER.warning(
                "Could not download the history of %s (%s), trying again later: %s",
                self.station.station_id,
                self.measurement_type.value,
                err,
            )
            self._next_reference_try = time.monotonic() + REFERENCE_RETRY.total_seconds()

            if self._reference is None:
                self._reference_error = f"the history could not be downloaded yet: {err}"
                self._notify()

            return

        self._reference = reference
        self._reference_error = None if reference else "; ".join(errors)
        self._reference_fetched_at = datetime.now(UTC)

        if self._store is not None:
            await self._store.async_save(
                {
                    "fetched_at": self._reference_fetched_at.isoformat(),
                    "reference": to_dict(reference) if reference else None,
                    "error": self._reference_error,
                }
            )

        if reference is None:
            _LOGGER.info(
                "No history for %s (%s): %s",
                self.station.station_id,
                self.measurement_type.value,
                self._reference_error,
            )
        else:
            _LOGGER.info(
                "History of %s (%s): %s days (%s, %s values left out)",
                self.station.station_id,
                self.measurement_type.value,
                reference.days,
                reference.quantity,
                reference.excluded,
            )

        self._notify()

    def _notify(self) -> None:
        """Tell the coordinator that the next update has something new."""
        if self.on_data_ready is not None:
            self.on_data_ready()

    async def async_shutdown(self) -> None:
        """Stop the background download (the entry is being unloaded)."""
        task = self._reference_task

        if task is not None and not task.done():
            task.cancel()

            try:
                await task
            except asyncio.CancelledError:
                pass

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
        await self._async_load_stored_reference()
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

        if not fallback:
            self._start_reference_refresh()

        observation = replace(
            observation_from_hubeau(self.measurement_type, self._history, recent),
            reference=self._reference,
            reference_error=self._reference_error,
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
