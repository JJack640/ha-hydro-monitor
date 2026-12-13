"""Tests for the eHYD provider definition and how it plugs into the integration."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.coordinator import HydroMonitorCoordinator
from custom_components.hydro_monitor.models import HydroMeasurementType, HydroObservation
from custom_components.hydro_monitor.providers.base import ProviderError
from custom_components.hydro_monitor.providers.ehyd.api import (
    EhydConnectionError,
    EhydError,
    EhydResponseError,
)
from custom_components.hydro_monitor.providers.ehyd.catalog import EhydCatalog
from custom_components.hydro_monitor.providers.ehyd.fetcher import EhydObservationFetcher
from custom_components.hydro_monitor.providers.ehyd.provider import (
    EHYD_PROVIDER,
    OBSERVATION_SENSOR_KEYS,
)
from custom_components.hydro_monitor.sensor import (
    SENSOR_DESCRIPTIONS,
    HydroObservationSensor,
)
from tests import ehyd_fixtures as fixtures

PROVIDER = "custom_components.hydro_monitor.providers.ehyd.provider"


def test_the_definition() -> None:
    assert EHYD_PROVIDER.id == "ehyd"
    assert EHYD_PROVIDER.name == "eHYD (Austria)"
    assert EHYD_PROVIDER.update_interval == timedelta(minutes=30)
    assert EHYD_PROVIDER.measurement_types == frozenset(
        {
            HydroMeasurementType.DISCHARGE,
            HydroMeasurementType.WATER_LEVEL,
            HydroMeasurementType.GROUNDWATER_LEVEL,
        }
    )
    assert EHYD_PROVIDER.create_catalog is EhydCatalog


def test_the_sensors_are_what_collected_readings_allow() -> None:
    keys = EHYD_PROVIDER.observation_sensor_keys

    assert keys == OBSERVATION_SENSOR_KEYS == {
        "value",
        "change_1d",
        "change_7d",
        "trend_state",
        "maximum_30d",
        "minimum_30d",
        "last_measurement",
        "measurement_age",
    }
    assert keys <= {description.key for description in SENSOR_DESCRIPTIONS}
    # A reading every half hour at best: no hourly trend; no ground level.
    assert "change_1h" not in keys and "depth_below_ground" not in keys
    # Nothing that only NIWIS, PEGELONLINE or Hub'Eau can fill.
    assert not keys & {"level_state", "low_water_class"}
    # Only groundwater has statistics per calendar day: it is placed among the years.
    for measurement_type in EHYD_PROVIDER.measurement_types:
        expected = (
            keys | {"percentile_rank", "history_class"}
            if measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL
            else keys
        )
        assert EHYD_PROVIDER.sensor_keys(measurement_type) == expected


def test_errors_are_provider_errors() -> None:
    for error in (EhydError, EhydConnectionError, EhydResponseError):
        assert issubclass(error, ProviderError)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("station_id", "collection_rows", "expected"),
    [
        (str(fixtures.BANGS), "surface", HydroMeasurementType.DISCHARGE),
        (str(fixtures.OBERTRUM), "surface", HydroMeasurementType.WATER_LEVEL),
        (str(fixtures.ACHAU), "groundwater", HydroMeasurementType.GROUNDWATER_LEVEL),
    ],
)
async def test_get_station_finds_the_collection_by_asking_both(
    station_id: str, collection_rows: str, expected: HydroMeasurementType
) -> None:
    rows = {
        "i000501:pegel_aktuell": fixtures.surface(),
        "i000501:grundwasser_aktuell": fixtures.groundwater(),
    }

    async def get_station(collection: str, hzbnr: str):
        return next(
            (r for r in rows[collection] if str(r["properties"]["hzbnr"]) == hzbnr), None
        )

    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.EhydClient") as client,
    ):
        client.return_value.async_get_station = AsyncMock(side_effect=get_station)

        station = await EHYD_PROVIDER.get_station(MagicMock(), station_id)

    assert station.provider == "ehyd" and station.station_id == station_id
    assert station.measurement_types == (expected,)
    asked = [c.args[0] for c in client.return_value.async_get_station.await_args_list]
    assert asked[0] == "i000501:pegel_aktuell"
    assert len(asked) == (2 if collection_rows == "groundwater" else 1)


@pytest.mark.asyncio
async def test_an_unknown_station_is_an_error_that_retries_the_setup() -> None:
    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.EhydClient") as client,
    ):
        client.return_value.async_get_station = AsyncMock(return_value=None)

        with pytest.raises(EhydResponseError, match="not found"):
            await EHYD_PROVIDER.get_station(MagicMock(), "999999")


def test_the_provider_creates_its_fetcher_with_home_assistant() -> None:
    station = MagicMock(station_id="200014")
    hass = MagicMock()

    with patch(f"{PROVIDER}.async_get_clientsession"):
        fetcher = EHYD_PROVIDER.create_fetcher(
            hass, station, HydroMeasurementType.DISCHARGE
        )

    assert isinstance(fetcher, EhydObservationFetcher)
    assert fetcher.station is station


def test_entity_ids_follow_the_usual_pattern() -> None:
    """Test an eHYD entity gets the same kind of unique id as every provider's."""
    station = MagicMock()
    station.provider, station.station_id = "ehyd", "200014"
    station.name = "Bangs"
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = station
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        HydroMeasurementType.DISCHARGE, 82.0, "m³/s", None
    )
    coordinator.last_update_success = True
    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "value")

    sensor = HydroObservationSensor(coordinator=coordinator, description=description)

    assert sensor.unique_id == "ehyd_200014_discharge_value"
