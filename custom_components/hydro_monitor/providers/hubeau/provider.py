"""The Hub'Eau provider definition."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ...const import PROVIDER_HUBEAU
from ...models import HydroMeasurementType, HydroStation
from ..base import ProviderDefinition
from .api import HubeauClient
from .catalog import HubeauCatalog
from .const import HYDRO_TO_HUBEAU_GRANDEUR, UPDATE_INTERVAL
from .fetcher import HubeauObservationFetcher
from .mapper import station_from_hubeau

# What a raw series of water levels or discharges allows: the value, its trends
# and extremes, and the age of the measurement. None of NIWIS's
# classifications, deciles or reference statistics exist here.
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
    """Fetch a hydrometry station from Hub'Eau."""
    client = HubeauClient(async_get_clientsession(hass))

    return station_from_hubeau(
        await client.async_get_station(station_id),
        tuple(HYDRO_TO_HUBEAU_GRANDEUR),
    )


def _create_fetcher(
    hass: HomeAssistant,
    station: HydroStation,
    measurement_type: HydroMeasurementType,
) -> HubeauObservationFetcher:
    """Create the fetcher for one config entry."""
    return HubeauObservationFetcher(
        HubeauClient(async_get_clientsession(hass)),
        station,
        measurement_type,
    )


HUBEAU_PROVIDER = ProviderDefinition(
    id=PROVIDER_HUBEAU,
    name="Hub'Eau",
    measurement_types=frozenset(HYDRO_TO_HUBEAU_GRANDEUR),
    update_interval=UPDATE_INTERVAL,
    observation_sensor_keys=OBSERVATION_SENSOR_KEYS,
    create_catalog=HubeauCatalog,
    get_station=_async_get_station,
    create_fetcher=_create_fetcher,
)
