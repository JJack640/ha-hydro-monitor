"""The Rijkswaterstaat (Netherlands) provider definition."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ...const import PROVIDER_RWS
from ...models import HydroMeasurementType, HydroStation
from ..base import ProviderDefinition
from .api import RwsClient, RwsResponseError
from .catalog import RwsCatalog
from .const import QUANTITY_BY_TYPE, UPDATE_INTERVAL
from .fetcher import RwsObservationFetcher
from .mapper import datum_of, pick_group, station_from_rws

# A series at 10-minute steps allows everything the raw-series providers have:
# the value, the 1-hour, 1-day and 7-day trends, the extremes of the last 30
# days and the age of the measurement. No classification, no history ranking
# (the service has no daily history) and no depth below ground.
OBSERVATION_SENSOR_KEYS = frozenset(
    {
        "value",
        "change_1h",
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
    """Fetch a location from the service: its name, position and quantities.

    One small request (5 to 40 KB) for the water level and the discharge; the
    location has the quantities it has a value for (any age), and a level keeps
    the datum of the group that has a current value (NAP first).
    """
    client = RwsClient(async_get_clientsession(hass))
    types = tuple(QUANTITY_BY_TYPE)
    groups = await client.async_get_latest([station_id], list(types))

    if not groups:
        raise RwsResponseError(f"Location {station_id} not found")

    available = tuple(
        measurement_type
        for measurement_type in types
        if pick_group(groups, measurement_type) is not None
    )

    if not available:
        raise RwsResponseError(f"Location {station_id} has no usable observations")

    level = pick_group(groups, HydroMeasurementType.WATER_LEVEL)

    return station_from_rws(
        groups[0].get("Locatie") or {"Code": station_id},
        available,
        datum=datum_of(level) if level is not None else None,
    )


def _create_fetcher(
    hass: HomeAssistant,
    station: HydroStation,
    measurement_type: HydroMeasurementType,
) -> RwsObservationFetcher:
    """Create the fetcher for one config entry."""
    return RwsObservationFetcher(
        RwsClient(async_get_clientsession(hass)), station, measurement_type, hass
    )


RWS_PROVIDER = ProviderDefinition(
    id=PROVIDER_RWS,
    name="Rijkswaterstaat (Netherlands)",
    measurement_types=frozenset(QUANTITY_BY_TYPE),
    update_interval=UPDATE_INTERVAL,
    observation_sensor_keys=OBSERVATION_SENSOR_KEYS,
    create_catalog=RwsCatalog,
    get_station=_async_get_station,
    create_fetcher=_create_fetcher,
)
