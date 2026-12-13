"""The eHYD (Austria) provider definition."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ...const import PROVIDER_EHYD
from ...models import HydroMeasurementType, HydroStation
from ..base import ProviderDefinition
from .api import EhydClient, EhydResponseError
from .catalog import EhydCatalog
from .const import (
    COLLECTION_BY_TYPE,
    COLLECTION_GROUNDWATER,
    COLLECTION_SURFACE,
    UPDATE_INTERVAL,
)
from .fetcher import EhydObservationFetcher
from .mapper import measurement_type_of, station_from_ehyd

# What a series of collected readings allows: the value, its 1-day and 7-day
# trend, the extremes of what has been collected, and the age of the measurement.
# No 1-hour trend (a reading every half hour at best), no depth below ground
# (the service has no ground level). The history starts with the days the website
# publishes, so the trends and extremes are there from the first update.
OBSERVATION_SENSOR_KEYS = frozenset(
    {
        "value",
        "change_1d",
        "change_7d",
        "trend_state",
        "maximum_30d",
        "minimum_30d",
        "last_measurement",
        "measurement_age",
    }
)


async def _async_get_station(hass: HomeAssistant, station_id: str) -> HydroStation:
    """Fetch a gauge or groundwater station from the service.

    The station id alone does not say which collection it is in, so the gauges
    are asked first and then the groundwater stations.
    """
    client = EhydClient(async_get_clientsession(hass))

    for collection in (COLLECTION_SURFACE, COLLECTION_GROUNDWATER):
        row = await client.async_get_station(collection, station_id)

        if row is None:
            continue

        measurement_type = measurement_type_of(
            row, groundwater=collection == COLLECTION_GROUNDWATER
        )

        if measurement_type is not None:
            return station_from_ehyd(row, measurement_type)

    raise EhydResponseError(f"Station {station_id} not found")


def _create_fetcher(
    hass: HomeAssistant,
    station: HydroStation,
    measurement_type: HydroMeasurementType,
) -> EhydObservationFetcher:
    """Create the fetcher for one config entry."""
    return EhydObservationFetcher(
        EhydClient(async_get_clientsession(hass)), station, measurement_type, hass
    )


# A groundwater station's statistics per calendar day place the level among the
# years (where a station has measured long enough).
OBSERVATION_SENSOR_KEYS_BY_TYPE = {
    HydroMeasurementType.GROUNDWATER_LEVEL: OBSERVATION_SENSOR_KEYS
    | {"percentile_rank", "history_class"},
}


EHYD_PROVIDER = ProviderDefinition(
    id=PROVIDER_EHYD,
    name="eHYD (Austria)",
    measurement_types=frozenset(COLLECTION_BY_TYPE),
    update_interval=UPDATE_INTERVAL,
    observation_sensor_keys=OBSERVATION_SENSOR_KEYS,
    observation_sensor_keys_by_type=OBSERVATION_SENSOR_KEYS_BY_TYPE,
    create_catalog=EhydCatalog,
    get_station=_async_get_station,
    create_fetcher=_create_fetcher,
)
