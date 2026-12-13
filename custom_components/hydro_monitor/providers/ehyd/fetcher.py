"""Fetch and assemble the current eHYD (Austria) observation for one station."""

from __future__ import annotations

import asyncio

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ...const import DOMAIN
from ...models import HydroMeasurementType, HydroObservation, HydroStation
from ..history import ObservationHistory
from .api import EhydClient, EhydConnectionError, EhydResponseError
from .const import COLLECTION_BY_TYPE, HISTORY_DAYS, UPDATE_BUDGET_SECONDS
from .mapper import observation_from_ehyd, reading_from_ehyd

_STORAGE_VERSION = 1


class EhydObservationFetcher:
    """Produces the eHYD observation for one station and measurement type.

    One small request per update (the station's row). The service only has the
    current value, so every new reading is added to the station's own history
    (kept in storage) and trends and extremes are calculated from that. Without
    `hass` (tests) the history stays in memory.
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

        return observation_from_ehyd(
            self.measurement_type,
            self._history.points(),
            reading.unit,
            stale=reading.stale,
        )
