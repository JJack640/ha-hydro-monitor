"""Tests for which sensors a config entry gets."""

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.coordinator import HydroMonitorCoordinator
from custom_components.hydro_monitor.models import (
    HydroMeasurementType,
    HydroObservation,
    HydroStation,
)
from custom_components.hydro_monitor.providers import PROVIDERS
from custom_components.hydro_monitor.providers.base import ProviderDefinition
from custom_components.hydro_monitor.sensor import (
    SENSOR_DESCRIPTIONS,
    HydroObservationSensor,
    async_setup_entry,
)


def _entry(
    provider: str,
    measurement_type: HydroMeasurementType = HydroMeasurementType.WATER_LEVEL,
) -> SimpleNamespace:
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = HydroStation(
        provider=provider,
        station_id="S1",
        name="Station",
        measurement_types=(measurement_type,),
    )
    coordinator.measurement_type = measurement_type
    coordinator.data = HydroObservation(measurement_type, 40.0, "cm", date(2026, 10, 23))
    coordinator.last_update_success = True
    return SimpleNamespace(runtime_data=SimpleNamespace(coordinator=coordinator))


def _provider(provider_id: str, keys: frozenset[str] | None) -> ProviderDefinition:
    return ProviderDefinition(
        id=provider_id,
        name=provider_id,
        measurement_types=frozenset(HydroMeasurementType),
        update_interval=timedelta(hours=1),
        observation_sensor_keys=keys,
        create_catalog=MagicMock(),
        get_station=AsyncMock(),
        create_fetcher=MagicMock(),
    )


async def _created_observation_keys(entry: SimpleNamespace) -> list[str]:
    add_entities = MagicMock()

    await async_setup_entry(MagicMock(), entry, add_entities)

    (entities,) = add_entities.call_args.args
    return [
        entity.entity_description.key
        for entity in entities
        if isinstance(entity, HydroObservationSensor)
    ]


@pytest.mark.asyncio
async def test_niwis_entry_gets_every_observation_sensor() -> None:
    """Test NIWIS (no key list) keeps every sensor it always had.

    The 50 sensors NIWIS entries had before a second provider existed must
    not change; sensors only another provider can fill are not added.
    """
    keys = await _created_observation_keys(_entry("niwis"))

    assert keys == [
        description.key
        for description in SENSOR_DESCRIPTIONS
        if description.providers is None
    ]
    assert len(keys) == 50
    assert "level_state" not in keys


@pytest.mark.asyncio
async def test_provider_with_a_key_list_only_gets_those_sensors() -> None:
    """Test a provider that cannot fill every sensor creates only its own."""
    limited = _provider("limited", frozenset({"value", "change_1d", "trend_state"}))

    with patch.dict(PROVIDERS, {"limited": limited}):
        keys = await _created_observation_keys(_entry("limited"))

    assert keys == ["value", "change_1d", "trend_state"]


@pytest.mark.asyncio
async def test_sensor_order_follows_the_description_order() -> None:
    """Test filtering keeps the order of SENSOR_DESCRIPTIONS."""
    limited = _provider("limited", frozenset({"trend_state", "value"}))

    with patch.dict(PROVIDERS, {"limited": limited}):
        keys = await _created_observation_keys(_entry("limited"))

    assert keys == ["value", "trend_state"]


@pytest.mark.asyncio
async def test_provider_only_sensor_needs_its_provider() -> None:
    """Test a provider-restricted sensor is created for that provider alone.

    A provider that lists no keys (all of them) still must not get a sensor
    that only another provider can ever fill.
    """
    everything = _provider("other", None)
    pegelonline = _provider("pegelonline", None)

    with patch.dict(PROVIDERS, {"other": everything, "pegelonline": pegelonline}):
        other_keys = await _created_observation_keys(_entry("other"))
        pegelonline_keys = await _created_observation_keys(_entry("pegelonline"))

    assert "level_state" not in other_keys
    assert "level_state" in pegelonline_keys


@pytest.mark.asyncio
async def test_sensor_keys_can_differ_by_measurement_type() -> None:
    """Test a provider can list other sensors for another measurement type."""
    provider = ProviderDefinition(
        id="typed",
        name="typed",
        measurement_types=frozenset(HydroMeasurementType),
        update_interval=timedelta(hours=1),
        observation_sensor_keys=frozenset({"value"}),
        create_catalog=MagicMock(),
        get_station=AsyncMock(),
        create_fetcher=MagicMock(),
        observation_sensor_keys_by_type={
            HydroMeasurementType.WATER_LEVEL: frozenset({"value", "trend_state"})
        },
    )

    with patch.dict(PROVIDERS, {"typed": provider}):
        water_level = await _created_observation_keys(
            _entry("typed", HydroMeasurementType.WATER_LEVEL)
        )
        discharge = await _created_observation_keys(
            _entry("typed", HydroMeasurementType.DISCHARGE)
        )

    assert water_level == ["value", "trend_state"]
    assert discharge == ["value"]  # not listed: falls back to the provider's set


@pytest.mark.asyncio
async def test_pegelonline_discharge_gets_no_water_level_state() -> None:
    """Test the MNW/MHW sensor exists for water levels only.

    Regression: a PEGELONLINE discharge entry used to get it too, enabled by
    default and permanently unavailable.
    """
    water_level = await _created_observation_keys(
        _entry("pegelonline", HydroMeasurementType.WATER_LEVEL)
    )
    discharge = await _created_observation_keys(
        _entry("pegelonline", HydroMeasurementType.DISCHARGE)
    )

    assert "level_state" in water_level
    assert "level_state" not in discharge
    assert set(water_level) - set(discharge) == {"level_state"}


@pytest.mark.asyncio
async def test_hourly_trend_only_for_providers_that_publish_every_few_minutes() -> None:
    """Test the 1-hour trend is for PEGELONLINE and Hub'Eau, not NIWIS or groundwater."""
    niwis = await _created_observation_keys(_entry("niwis"))
    pegelonline = await _created_observation_keys(_entry("pegelonline"))
    hubeau = await _created_observation_keys(_entry("hubeau"))
    hubeau_groundwater = await _created_observation_keys(
        _entry("hubeau", HydroMeasurementType.GROUNDWATER_LEVEL)
    )

    assert "change_1h" not in niwis  # daily values
    assert "change_1h" in pegelonline
    assert "change_1h" in hubeau
    assert "change_1h" not in hubeau_groundwater  # hourly, updated daily


@pytest.mark.asyncio
async def test_ehyd_entries_get_only_what_collected_readings_allow() -> None:
    """Test Austria: trends and extremes yes, no hourly trend and no Hub'Eau history."""
    for measurement_type in (
        HydroMeasurementType.DISCHARGE,
        HydroMeasurementType.WATER_LEVEL,
        HydroMeasurementType.GROUNDWATER_LEVEL,
    ):
        keys = await _created_observation_keys(_entry("ehyd", measurement_type))

        assert {"value", "change_1d", "change_7d", "maximum_30d", "minimum_30d"} <= set(keys)
        assert not set(keys) & {"change_1h", "level_state"}
        # The groundwater statistics per calendar day place the level among the years.
        has_history = {"percentile_rank", "history_class"} <= set(keys)
        assert has_history is (measurement_type is HydroMeasurementType.GROUNDWATER_LEVEL)


@pytest.mark.asyncio
async def test_rws_entries_get_the_raw_series_sensors_including_the_hourly_trend() -> None:
    """Test the Netherlands: every sensor a 10-minute series fills is created.

    Regression: the 1-hour trend was missing because its description lists the
    providers it is for.
    """
    from custom_components.hydro_monitor.providers.rws.provider import (
        OBSERVATION_SENSOR_KEYS,
    )

    for measurement_type in (
        HydroMeasurementType.WATER_LEVEL,
        HydroMeasurementType.DISCHARGE,
    ):
        keys = await _created_observation_keys(_entry("rws", measurement_type))

        assert set(keys) == OBSERVATION_SENSOR_KEYS
