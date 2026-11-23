"""The contract between Hydro Monitor and its data providers.

A provider is a public hydrological data service. The integration talks to
every provider through the same few operations and never imports a
provider's own code outside of `providers/<name>/`:

* find stations near a location (config flow; one catalog per flow),
* load one station by id (setup),
* create a fetcher that produces the current observation for one station and
  measurement type (coordinator).

Adding a provider means writing its client, mapper and fetcher, describing
it with a `ProviderDefinition` and registering it in `providers/__init__.py`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from homeassistant.core import HomeAssistant

from ..models import HydroMeasurementType, HydroObservation, HydroStation


class ProviderError(Exception):
    """Base class for errors raised by a data provider."""


class ObservationFetcher(Protocol):
    """Produces the current observation for one station and measurement type.

    A fetcher belongs to one config entry and may keep its own caches between
    updates. It raises `ProviderError` only when the primary measurement is
    unavailable; failures of optional extras are recorded on the returned
    observation instead.
    """

    async def async_update(self) -> HydroObservation:
        """Fetch and map the latest observation."""


class StationCatalog(Protocol):
    """Finds the stations of one provider near a location."""

    async def async_nearby_stations(
        self,
        measurement_type: HydroMeasurementType,
        *,
        latitude: float,
        longitude: float,
        limit: int | None = None,
    ) -> list[HydroStation]:
        """Return stations sorted by distance, with `distance_km` set.

        `limit=None` returns every station of that measurement type.
        """


class SearchableStationCatalog(StationCatalog, Protocol):
    """A catalog that can search by name without listing every station.

    Optional. The default search lists every station via `async_nearby_stations`
    (`limit=None`) and filters by name, which suits a provider with a small,
    cacheable catalog. A provider whose catalog is too big or too slow to list
    (Hub'Eau) implements this instead.
    """

    async def async_search_stations(
        self,
        measurement_type: HydroMeasurementType,
        query: str,
        *,
        latitude: float,
        longitude: float,
        limit: int,
    ) -> list[HydroStation]:
        """Return up to `limit` stations whose name matches, nearest first."""


type CatalogFactory = Callable[[HomeAssistant], StationCatalog]
type StationLoader = Callable[[HomeAssistant, str], Awaitable[HydroStation]]
type FetcherFactory = Callable[
    [HomeAssistant, HydroStation, HydroMeasurementType], ObservationFetcher
]


@dataclass(frozen=True, slots=True)
class ProviderDefinition:
    """Describes one data provider to the integration."""

    # Stored in config entries and prefixed to every unique id: never change.
    id: str
    name: str
    measurement_types: frozenset[HydroMeasurementType]
    update_interval: timedelta
    # Keys of the observation sensors this provider can fill. None means
    # every sensor the integration defines.
    observation_sensor_keys: frozenset[str] | None
    # (hass) -> catalog. Called once per config flow, so a catalog may cache
    # what it loads for the lifetime of that flow.
    create_catalog: CatalogFactory
    # async (hass, station_id) -> station
    get_station: StationLoader
    # (hass, station, measurement_type) -> fetcher
    create_fetcher: FetcherFactory
    # Sensor keys per measurement type, for a provider that can fill a sensor
    # for one type only (e.g. a water-level classification). A type missing
    # here falls back to `observation_sensor_keys`.
    observation_sensor_keys_by_type: (
        Mapping[HydroMeasurementType, frozenset[str]] | None
    ) = None

    def sensor_keys(
        self, measurement_type: HydroMeasurementType
    ) -> frozenset[str] | None:
        """Return the observation sensor keys for a measurement type.

        None means every sensor the integration defines.
        """
        if (
            self.observation_sensor_keys_by_type is not None
            and measurement_type in self.observation_sensor_keys_by_type
        ):
            return self.observation_sensor_keys_by_type[measurement_type]

        return self.observation_sensor_keys
