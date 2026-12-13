"""Tests for the Rijkswaterstaat provider definition and how it plugs in."""

from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.coordinator import HydroMonitorCoordinator
from custom_components.hydro_monitor.models import HydroMeasurementType, HydroObservation
from custom_components.hydro_monitor.providers.rws import mapper
from custom_components.hydro_monitor.providers.rws.api import RwsResponseError
from custom_components.hydro_monitor.providers.rws.catalog import RwsCatalog
from custom_components.hydro_monitor.providers.rws.fetcher import RwsObservationFetcher
from custom_components.hydro_monitor.providers.rws.provider import (
    OBSERVATION_SENSOR_KEYS,
    RWS_PROVIDER,
)
from custom_components.hydro_monitor.sensor import SENSOR_DESCRIPTIONS, HydroObservationSensor
from tests import rws_fixtures as fixtures

PROVIDER = "custom_components.hydro_monitor.providers.rws.provider"
LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE


@pytest.fixture(autouse=True)
def captured_clock(monkeypatch):
    monkeypatch.setattr(mapper, "_now", lambda: fixtures.CAPTURED_AT)


def test_the_definition() -> None:
    assert RWS_PROVIDER.id == "rws"
    assert RWS_PROVIDER.name == "Rijkswaterstaat (Netherlands)"
    assert RWS_PROVIDER.update_interval == timedelta(minutes=10)
    assert RWS_PROVIDER.measurement_types == frozenset({LEVEL, DISCHARGE})
    assert RWS_PROVIDER.create_catalog is RwsCatalog


def test_the_sensors_are_the_ones_a_raw_series_allows() -> None:
    assert OBSERVATION_SENSOR_KEYS == {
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
    for measurement_type in (LEVEL, DISCHARGE):
        assert RWS_PROVIDER.sensor_keys(measurement_type) == OBSERVATION_SENSOR_KEYS

    defined = {description.key for description in SENSOR_DESCRIPTIONS}
    assert OBSERVATION_SENSOR_KEYS <= defined


@pytest.mark.asyncio
async def test_get_station_asks_one_small_request_for_both_quantities() -> None:
    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.RwsClient") as client,
    ):
        client.return_value.async_get_latest = AsyncMock(
            return_value=fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"]
        )

        station = await RWS_PROVIDER.get_station(MagicMock(), fixtures.LOBITH)

    assert station.provider == "rws" and station.station_id == fixtures.LOBITH
    assert station.name == "Lobith, Bovenrijn, Tolkamer"
    assert station.measurement_types == (LEVEL, DISCHARGE)
    assert station.elevation_system == "NAP"
    assert station.latitude is not None
    client.return_value.async_get_latest.assert_awaited_once_with(
        [fixtures.LOBITH], [LEVEL, DISCHARGE]
    )


@pytest.mark.asyncio
async def test_a_location_with_one_quantity_has_one_type() -> None:
    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.RwsClient") as client,
    ):
        client.return_value.async_get_latest = AsyncMock(
            return_value=fixtures.latest(fixtures.YERSEKE)["WaarnemingenLijst"]
        )

        station = await RWS_PROVIDER.get_station(MagicMock(), fixtures.YERSEKE)

    assert station.measurement_types == (LEVEL,)


@pytest.mark.asyncio
async def test_a_location_with_two_datums_keeps_the_preferred_one() -> None:
    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.RwsClient") as client,
    ):
        client.return_value.async_get_latest = AsyncMock(
            return_value=fixtures.latest(fixtures.MAASTRICHT)["WaarnemingenLijst"]
        )

        station = await RWS_PROVIDER.get_station(MagicMock(), fixtures.MAASTRICHT)

    assert station.elevation_system == "NAP"


@pytest.mark.asyncio
async def test_a_location_without_any_answer_is_an_error_that_retries_the_setup() -> None:
    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.RwsClient") as client,
    ):
        client.return_value.async_get_latest = AsyncMock(return_value=[])

        with pytest.raises(RwsResponseError, match="not found"):
            await RWS_PROVIDER.get_station(MagicMock(), "nowhere")


@pytest.mark.asyncio
async def test_a_location_with_only_junk_is_an_error() -> None:
    junk = fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"][:1]
    junk[0] = {**junk[0], "MetingenLijst": [{"Tijdstip": "2026-12-13T19:30:00+01:00", "Meetwaarde": {"Waarde_Numeriek": 99999}}]}

    with (
        patch(f"{PROVIDER}.async_get_clientsession"),
        patch(f"{PROVIDER}.RwsClient") as client,
    ):
        client.return_value.async_get_latest = AsyncMock(return_value=junk)

        with pytest.raises(RwsResponseError, match="no usable"):
            await RWS_PROVIDER.get_station(MagicMock(), fixtures.LOBITH)


def test_the_provider_creates_its_fetcher_with_home_assistant() -> None:
    station = MagicMock(station_id="lobith.bovenrijn.tolkamer", elevation_system="NAP")

    with patch(f"{PROVIDER}.async_get_clientsession"):
        fetcher = RWS_PROVIDER.create_fetcher(MagicMock(), station, LEVEL)

    assert isinstance(fetcher, RwsObservationFetcher)
    assert fetcher.station is station


def test_entity_ids_follow_the_usual_pattern() -> None:
    station = MagicMock()
    station.provider, station.station_id = "rws", "lobith.bovenrijn.tolkamer"
    station.name = "Lobith"
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = station
    coordinator.measurement_type = LEVEL
    coordinator.data = HydroObservation(LEVEL, 796.0, "cm", None)
    coordinator.last_update_success = True
    description = next(d for d in SENSOR_DESCRIPTIONS if d.key == "value")

    sensor = HydroObservationSensor(coordinator=coordinator, description=description)

    assert sensor.unique_id == "rws_lobith.bovenrijn.tolkamer_water_level_value"
