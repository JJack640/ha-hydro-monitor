"""Fetch and assemble the current eHYD (Austria) observation for one station."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import date

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ...const import DOMAIN
from ...models import (
    HydroMeasurementType,
    HydroObservation,
    HydroReference,
    HydroStation,
)
from ..history import ObservationHistory
from .api import EhydClient, EhydConnectionError, EhydError, EhydResponseError
from .const import (
    COLLECTION_BY_TYPE,
    DIAGRAM_BUDGET_SECONDS,
    DIAGRAM_GROUNDWATER,
    DIAGRAM_GROUNDWATER_LONGTERM,
    DIAGRAM_REFRESH,
    DIAGRAM_RETRY,
    DIAGRAM_SURFACE,
    HISTORY_DAYS,
    SEED_SPACING_GROUNDWATER,
    SEED_SPACING_SURFACE,
    UPDATE_BUDGET_SECONDS,
)
from .mapper import (
    observation_from_ehyd,
    points_from_groundwater_diagram,
    points_from_surface_diagram,
    reading_from_ehyd,
    reference_from_longterm,
    thresholds_from_diagram,
)

_LOGGER = logging.getLogger(__name__)

_STORAGE_VERSION = 1


class EhydObservationFetcher:
    """Produces the eHYD observation for one station and measurement type.

    One small request per update (the station's row). The collections only have
    the current value, so every new reading is added to the station's own history
    (kept in storage) and trends and extremes are calculated from that. The
    website's diagram endpoints give a head start: the last 7 days of a gauge or
    30 days of a groundwater station fill that history at once, the gauge's
    marks become the thresholds, and a groundwater station's statistics place
    today's level among the years. They are undocumented, so they are asked
    about once a day and a failure only means the collected history carries on.
    Without `hass` (tests) the history stays in memory.
    """

    def __init__(
        self,
        client: EhydClient,
        station: HydroStation,
        measurement_type: HydroMeasurementType,
        hass: HomeAssistant | None = None,
    ) -> None:
        """Initialize the fetcher."""
        self.client = client
        self.station = station
        self.measurement_type = measurement_type
        self._collection = COLLECTION_BY_TYPE[measurement_type]
        self._groundwater = measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL
        self._history = ObservationHistory(
            Store(
                hass,
                _STORAGE_VERSION,
                f"{DOMAIN}.ehyd_history_{station.station_id}_{measurement_type.value}",
            )
            if hass is not None
            else None,
            HISTORY_DAYS,
        )
        self._diagram_next_try = 0.0
        self._thresholds: dict[str, float] | None = None
        self._reference: HydroReference | None = None
        self._reference_error: str | None = None
        self._reference_day: date | None = None
        self._reference_next_try = 0.0

    async def async_update(self) -> HydroObservation:
        """Fetch the station's row and map it with the collected history.

        Raises EhydError when the row cannot be fetched or the station is gone.
        """
        await self._history.async_load()

        try:
            async with asyncio.timeout(UPDATE_BUDGET_SECONDS):
                row = await self.client.async_get_station(
                    self._collection, self.station.station_id
                )
        except TimeoutError as err:
            raise EhydConnectionError(
                f"The service did not answer within {UPDATE_BUDGET_SECONDS} seconds"
            ) from err

        if row is None:
            raise EhydResponseError(
                f"Station {self.station.station_id} is no longer in the service"
            )

        reading = reading_from_ehyd(row, groundwater=self._groundwater)

        if reading.timestamp is not None and reading.value is not None:
            self._history.add(reading.timestamp, reading.value)

        await self._async_refresh_diagrams()

        if self._groundwater and reading.timestamp is not None:
            await self._async_refresh_reference(reading.timestamp.date(), reading.unit)

        return observation_from_ehyd(
            self.measurement_type,
            self._history.points(),
            reading.unit,
            stale=reading.stale,
            reference=self._reference,
            reference_error=self._reference_error,
            thresholds=self._thresholds,
        )

    async def _async_refresh_diagrams(self) -> None:
        """Fill the history from the diagram endpoint, once a day; never raises."""
        if time.monotonic() < self._diagram_next_try:
            return

        kind = DIAGRAM_GROUNDWATER if self._groundwater else DIAGRAM_SURFACE

        try:
            async with asyncio.timeout(DIAGRAM_BUDGET_SECONDS):
                data = await self.client.async_get_diagram(kind, self.station.station_id)
        except (EhydError, TimeoutError) as err:
            self._diagram_next_try = time.monotonic() + DIAGRAM_RETRY.total_seconds()
            _LOGGER.debug(
                "No diagram data for eHYD station %s: %s", self.station.station_id, err
            )
            return

        self._diagram_next_try = time.monotonic() + DIAGRAM_REFRESH.total_seconds()

        if not data:
            return

        if self._groundwater:
            self._history.merge(
                points_from_groundwater_diagram(data), SEED_SPACING_GROUNDWATER
            )
        else:
            self._history.merge(points_from_surface_diagram(data), SEED_SPACING_SURFACE)
            self._thresholds = thresholds_from_diagram(data) or None

    async def _async_refresh_reference(self, day: date, unit: str | None) -> None:
        """Place the level among the years (groundwater), once per calendar day.

        Keeps the reference of an earlier day when the statistics cannot be read
        (and the day's own when it is already known); never raises.
        """
        if self._reference_day == day or time.monotonic() < self._reference_next_try:
            return

        try:
            async with asyncio.timeout(DIAGRAM_BUDGET_SECONDS):
                data = await self.client.async_get_diagram(
                    DIAGRAM_GROUNDWATER_LONGTERM, self.station.station_id
                )
        except (EhydError, TimeoutError) as err:
            self._reference_next_try = time.monotonic() + DIAGRAM_RETRY.total_seconds()
            _LOGGER.debug(
                "No statistics for eHYD station %s: %s", self.station.station_id, err
            )

            if self._reference is None:
                self._reference_error = f"the statistics could not be read ({err})"

            return

        self._reference, self._reference_error = reference_from_longterm(data, day, unit)
        self._reference_day = day
