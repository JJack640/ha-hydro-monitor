"""The Hub'Eau provider definition."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ...const import PROVIDER_HUBEAU
from ...models import HydroMeasurementType, HydroStation
from ..base import ProviderDefinition
from .api import HubeauClient
from .catalog import HubeauCatalog
from .const import HUBEAU_MEASUREMENT_TYPES, HYDRO_TO_HUBEAU_GRANDEUR, UPDATE_INTERVAL
from .fetcher import HubeauGroundwaterFetcher, HubeauObservationFetcher
from .mapper import groundwater_station_from_hubeau, station_from_hubeau

# What a raw series of water levels or discharges allows: the value, its trends
# and extremes, and the age of the measurement. None of NIWIS's
# classifications, deciles or reference statistics exist here.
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
        # The station's own history (daily values), for the gauges.
        "percentile_rank",
        "history_class",
    }
)


# Groundwater has hourly values, mostly updated once a day: no 1-hour trend, and
# no history ranking yet; but the depth below ground surface.
OBSERVATION_SENSOR_KEYS_BY_TYPE = {
    HydroMeasurementType.GROUNDWATER_LEVEL: (
        OBSERVATION_SENSOR_KEYS - {"change_1h", "percentile_rank", "history_class"}
    )
    | {"depth_below_ground"},
}


def _is_groundwater(station_id: str) -> bool:
    """Return whether a station id is a groundwater code (BSS, "01673X0009/F").

    Hydrometry codes ("A060005050") never contain a slash, so the id alone
    tells the API to ask.
    """
    return "/" in station_id


async def _async_get_station(hass: HomeAssistant, station_id: str) -> HydroStation:
    """Fetch a hydrometry or groundwater station from Hub'Eau."""
    client = HubeauClient(async_get_clientsession(hass))

    if _is_groundwater(station_id):
        return groundwater_station_from_hubeau(
            await client.async_get_groundwater_station(station_id)
        )

    return station_from_hubeau(
        await client.async_get_station(station_id),
        tuple(HYDRO_TO_HUBEAU_GRANDEUR),
    )


def _create_fetcher(
    hass: HomeAssistant,
    station: HydroStation,
    measurement_type: HydroMeasurementType,
) -> HubeauObservationFetcher | HubeauGroundwaterFetcher:
    """Create the fetcher for one config entry."""
    client = HubeauClient(async_get_clientsession(hass))

    if measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL:
        return HubeauGroundwaterFetcher(client, station)

    return HubeauObservationFetcher(client, station, measurement_type, hass)


HUBEAU_PROVIDER = ProviderDefinition(
    id=PROVIDER_HUBEAU,
    name="Hub'Eau",
    measurement_types=HUBEAU_MEASUREMENT_TYPES,
    update_interval=UPDATE_INTERVAL,
    observation_sensor_keys=OBSERVATION_SENSOR_KEYS,
    observation_sensor_keys_by_type=OBSERVATION_SENSOR_KEYS_BY_TYPE,
    create_catalog=HubeauCatalog,
    get_station=_async_get_station,
    create_fetcher=_create_fetcher,
)
