"""Fetch and assemble the current Rijkswaterstaat observation for one location."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ...const import DOMAIN
from ...models import HydroMeasurementType, HydroObservation, HydroStation
from ..history import ObservationHistory
from .api import RwsClient, RwsConnectionError
from .const import (
    DISPLAY_UNIT_BY_TYPE,
    HISTORY_DAYS,
    HISTORY_SPACING,
    RECENT_WINDOW,
    SEED_DAYS,
    UPDATE_BUDGET_SECONDS,
)
from .mapper import datum_of, observation_from_rws, pick_group, points_of

_STORAGE_VERSION = 1


class RwsObservationFetcher:
    """Produces the observation for one location and measurement type.

    The service has a series at 10-minute steps, so a new entry downloads the
    last 31 days once (about 2.4 MB, 3 seconds) and has its trends and extremes
    at once. After that an update asks only for the last three hours; after a gap
    (Home Assistant was off) for the gap. The points are kept in the entry's own
    history (storage): one per 10 minutes for the last three hours, one per half
    hour before. Without `hass` (tests) the history stays in memory.
    """

    def __init__(
        self,
        client: RwsClient,
        station: HydroStation,
        measurement_type: HydroMeasurementType,
        hass: HomeAssistant | None = None,
    ) -> None:
        """Initialize the fetcher."""
        self.client = client
        self.station = station
        self.measurement_type = measurement_type
        # A level against a datum keeps it: the history must not mix two.
        self._datum = (
            station.elevation_system
            if measurement_type is HydroMeasurementType.WATER_LEVEL
            else None
        )
        self._history = ObservationHistory(
            Store(
                hass,
                _STORAGE_VERSION,
                f"{DOMAIN}.rws_history_{station.station_id}_{measurement_type.value}",
            )
            if hass is not None
            else None,
            HISTORY_DAYS,
        )

    def _window_start(self, now: datetime) -> datetime:
        """Return where to start reading: the whole history for a new entry."""
        points = self._history.points()
        earliest = now - timedelta(days=SEED_DAYS)

        if not points:
            return earliest

        return max(earliest, min(now - RECENT_WINDOW, points[-1][0]))

    async def async_update(self) -> HydroObservation:
        """Read what is new and map the history.

        Raises RwsError when the service cannot be read.
        """
        await self._history.async_load()
        now = datetime.now(UTC)

        try:
            async with asyncio.timeout(UPDATE_BUDGET_SECONDS):
                groups = await self.client.async_get_series(
                    self.station.station_id,
                    self.measurement_type,
                    self._window_start(now),
                    now,
                )
        except TimeoutError as err:
            raise RwsConnectionError(
                f"The service did not answer within {UPDATE_BUDGET_SECONDS} seconds"
            ) from err

        group = pick_group(groups, self.measurement_type, datum=self._datum, now=now)

        if group is not None:
            if self._datum is None and self.measurement_type is HydroMeasurementType.WATER_LEVEL:
                self._datum = datum_of(group)

            self._history.add_many(points_of(group, self.measurement_type))
            self._history.compact(now - RECENT_WINDOW, HISTORY_SPACING)

        points = self._history.points()

        if not points:
            return HydroObservation(
                self.measurement_type,
                None,
                DISPLAY_UNIT_BY_TYPE[self.measurement_type],
                None,
                sample_count=0,
            )

        return observation_from_rws(self.measurement_type, points)
