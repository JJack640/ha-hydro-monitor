"""Tests for the provider registry and the NIWIS provider definition."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers import (
    PROVIDERS,
    get_provider,
    providers_for,
)
from custom_components.hydro_monitor.providers.base import ProviderError
from custom_components.hydro_monitor.providers.niwis.api import (
    NiwisConnectionError,
    NiwisError,
    NiwisResponseError,
)
from custom_components.hydro_monitor.providers.niwis.catalog import NiwisCatalog
from custom_components.hydro_monitor.providers.niwis.fetcher import (
    NiwisObservationFetcher,
)
from custom_components.hydro_monitor.providers.hubeau.provider import HUBEAU_PROVIDER
from custom_components.hydro_monitor.providers.ehyd.provider import EHYD_PROVIDER
from custom_components.hydro_monitor.providers.rws.provider import RWS_PROVIDER
from custom_components.hydro_monitor.providers.niwis.provider import NIWIS_PROVIDER
from custom_components.hydro_monitor.providers.pegelonline.provider import (
    PEGELONLINE_PROVIDER,
)


def test_providers_are_registered() -> None:
    """Test the registry holds each provider under its stored id."""
    assert get_provider("niwis") is NIWIS_PROVIDER
    assert get_provider("pegelonline") is PEGELONLINE_PROVIDER
    assert get_provider("hubeau") is HUBEAU_PROVIDER
    assert get_provider("ehyd") is EHYD_PROVIDER
    assert get_provider("rws") is RWS_PROVIDER
    assert set(PROVIDERS) == {"niwis", "pegelonline", "hubeau", "ehyd", "rws"}


def test_provider_id_is_the_stable_stored_value() -> None:
    """Test the id that prefixes every unique id never changes."""
    assert NIWIS_PROVIDER.id == "niwis"


def test_unknown_provider_raises_key_error() -> None:
    """Test a config entry naming an unknown provider is detectable."""
    with pytest.raises(KeyError):
        get_provider("does_not_exist")


@pytest.mark.parametrize(
    ("measurement_type", "expected"),
    [
        (
            HydroMeasurementType.DISCHARGE,
            [
                NIWIS_PROVIDER,
                PEGELONLINE_PROVIDER,
                HUBEAU_PROVIDER,
                EHYD_PROVIDER,
                RWS_PROVIDER,
            ],
        ),
        (
            HydroMeasurementType.WATER_LEVEL,
            [
                NIWIS_PROVIDER,
                PEGELONLINE_PROVIDER,
                HUBEAU_PROVIDER,
                EHYD_PROVIDER,
                RWS_PROVIDER,
            ],
        ),
        (
            HydroMeasurementType.GROUNDWATER_LEVEL,
            [NIWIS_PROVIDER, HUBEAU_PROVIDER, EHYD_PROVIDER],
        ),
        (HydroMeasurementType.SPRING_DISCHARGE, [NIWIS_PROVIDER]),
    ],
)
def test_providers_for_each_measurement_type(
    measurement_type: HydroMeasurementType,
    expected: list,
) -> None:
    """Test which providers are asked for which measurement type.

    NIWIS serves all four; PEGELONLINE and Rijkswaterstaat the two
    surface-water ones; Hub'Eau and eHYD those and groundwater.
    """
    assert providers_for(measurement_type) == expected


def test_niwis_definition_keeps_todays_behaviour() -> None:
    """Test the values that existing NIWIS entries depend on."""
    assert NIWIS_PROVIDER.name == "NIWIS"
    assert NIWIS_PROVIDER.update_interval == timedelta(hours=6)
    # None = every sensor the integration defines, i.e. no filtering.
    assert NIWIS_PROVIDER.observation_sensor_keys is None
    assert NIWIS_PROVIDER.create_catalog is NiwisCatalog


@pytest.mark.parametrize(
    "error",
    [NiwisError, NiwisConnectionError, NiwisResponseError],
)
def test_niwis_errors_are_provider_errors(error: type[Exception]) -> None:
    """Test generic code can catch NIWIS failures as ProviderError."""
    assert issubclass(error, ProviderError)


def test_create_fetcher_builds_a_niwis_fetcher() -> None:
    """Test the NIWIS provider creates the NIWIS fetcher for an entry."""
    station = HydroStation(
        provider="niwis",
        station_id="DESM_DEBY16607001",
        name="Inkofen",
        measurement_types=(HydroMeasurementType.DISCHARGE,),
    )

    with patch(
        "custom_components.hydro_monitor.providers.niwis.provider.async_get_clientsession"
    ):
        fetcher = NIWIS_PROVIDER.create_fetcher(
            MagicMock(), station, HydroMeasurementType.DISCHARGE
        )

    assert isinstance(fetcher, NiwisObservationFetcher)
    assert fetcher.station is station
    assert fetcher.measurement_type is HydroMeasurementType.DISCHARGE


@pytest.mark.asyncio
async def test_get_station_maps_the_niwis_station() -> None:
    """Test a station is loaded through the NIWIS client and mapper."""
    raw = {"messstelleNr": "DESM_DEBY16607001", "name": "Inkofen"}
    expected = HydroStation(
        provider="niwis",
        station_id="DESM_DEBY16607001",
        name="Inkofen",
        measurement_types=(),
    )

    with (
        patch(
            "custom_components.hydro_monitor.providers.niwis.provider.async_get_clientsession"
        ),
        patch(
            "custom_components.hydro_monitor.providers.niwis.provider.NiwisClient"
        ) as client,
        patch(
            "custom_components.hydro_monitor.providers.niwis.provider.station_from_niwis",
            return_value=expected,
        ) as mapper,
    ):
        client.return_value.async_get_station = MagicMock(
            side_effect=lambda station_id: _awaitable(raw)
        )

        station = await NIWIS_PROVIDER.get_station(MagicMock(), "DESM_DEBY16607001")

    assert station is expected
    mapper.assert_called_once_with(raw)


async def _awaitable(value: object) -> object:
    return value


# --- PEGELONLINE -------------------------------------------------------------


def test_pegelonline_definition() -> None:
    """Test the values the PEGELONLINE entries are built on."""
    assert PEGELONLINE_PROVIDER.id == "pegelonline"
    assert PEGELONLINE_PROVIDER.name == "PEGELONLINE"
    assert PEGELONLINE_PROVIDER.measurement_types == frozenset(
        {HydroMeasurementType.WATER_LEVEL, HydroMeasurementType.DISCHARGE}
    )
    assert PEGELONLINE_PROVIDER.update_interval == timedelta(minutes=30)


def test_pegelonline_sensor_keys_are_real_sensors() -> None:
    """Test a typo in the key list cannot silently drop a sensor."""
    from custom_components.hydro_monitor.sensor import SENSOR_DESCRIPTIONS

    all_keys = {description.key for description in SENSOR_DESCRIPTIONS}

    assert PEGELONLINE_PROVIDER.observation_sensor_keys is not None
    assert PEGELONLINE_PROVIDER.observation_sensor_keys <= all_keys


def test_pegelonline_sensors_are_only_what_a_raw_series_can_fill() -> None:
    """Test no NIWIS classification or reference statistic is offered."""
    keys = PEGELONLINE_PROVIDER.observation_sensor_keys

    assert keys == {
        "value",
        "change_1h",
        "change_1d",
        "change_7d",
        "trend_state",
        "level_state",
        "maximum_30d",
        "minimum_30d",
        "last_measurement",
        "measurement_age",
    }


def test_pegelonline_errors_are_provider_errors() -> None:
    """Test generic code can catch PEGELONLINE failures as ProviderError."""
    from custom_components.hydro_monitor.providers.pegelonline.api import (
        PegelonlineConnectionError,
        PegelonlineError,
        PegelonlineResponseError,
    )

    for error in (PegelonlineError, PegelonlineConnectionError, PegelonlineResponseError):
        assert issubclass(error, ProviderError)


def test_create_catalog_is_the_pegelonline_catalog() -> None:
    """Test the config flow gets this provider's catalog."""
    from custom_components.hydro_monitor.providers.pegelonline.catalog import (
        PegelonlineCatalog,
    )

    assert PEGELONLINE_PROVIDER.create_catalog is PegelonlineCatalog


def test_create_pegelonline_fetcher() -> None:
    """Test the provider creates its fetcher for an entry."""
    from custom_components.hydro_monitor.providers.pegelonline.fetcher import (
        PegelonlineObservationFetcher,
    )

    station = HydroStation(
        provider="pegelonline",
        station_id="u1",
        name="Kaub",
        measurement_types=(HydroMeasurementType.WATER_LEVEL,),
    )

    with patch(
        "custom_components.hydro_monitor.providers.pegelonline.provider.async_get_clientsession"
    ):
        fetcher = PEGELONLINE_PROVIDER.create_fetcher(
            MagicMock(), station, HydroMeasurementType.WATER_LEVEL
        )

    assert isinstance(fetcher, PegelonlineObservationFetcher)
    assert fetcher.station is station


@pytest.mark.asyncio
async def test_pegelonline_get_station_maps_the_response() -> None:
    """Test a station is loaded by uuid through the client and mapper."""
    from tests import pegelonline_fixtures as fixtures

    raw = fixtures.station(fixtures.KAUB)

    with (
        patch(
            "custom_components.hydro_monitor.providers.pegelonline.provider.async_get_clientsession"
        ),
        patch(
            "custom_components.hydro_monitor.providers.pegelonline.provider.PegelonlineClient"
        ) as client,
    ):
        client.return_value.async_get_station = MagicMock(
            side_effect=lambda station_id: _awaitable(raw)
        )

        station = await PEGELONLINE_PROVIDER.get_station(MagicMock(), fixtures.KAUB)

    assert station.provider == "pegelonline"
    assert station.station_id == fixtures.KAUB
    assert station.name == "Kaub"
    client.return_value.async_get_station.assert_called_once_with(fixtures.KAUB)


# --- sensor keys per measurement type -----------------------------------------


def _provider_with(**overrides):
    from datetime import timedelta
    from unittest.mock import AsyncMock

    from custom_components.hydro_monitor.providers.base import ProviderDefinition

    values = {
        "id": "x",
        "name": "X",
        "measurement_types": frozenset(HydroMeasurementType),
        "update_interval": timedelta(hours=1),
        "observation_sensor_keys": frozenset({"value", "change_1d"}),
        "create_catalog": MagicMock(),
        "get_station": AsyncMock(),
        "create_fetcher": MagicMock(),
    }
    values.update(overrides)
    return ProviderDefinition(**values)


def test_sensor_keys_default_to_the_providers_set() -> None:
    """Test a provider without a per-type map answers the same for every type."""
    provider = _provider_with()

    for measurement_type in HydroMeasurementType:
        assert provider.sensor_keys(measurement_type) == {"value", "change_1d"}


def test_sensor_keys_none_means_every_sensor() -> None:
    """Test None (NIWIS) stays None for every type."""
    provider = _provider_with(observation_sensor_keys=None)

    assert provider.sensor_keys(HydroMeasurementType.DISCHARGE) is None


def test_sensor_keys_by_type_win_and_fall_back() -> None:
    """Test a listed type uses its own set, an unlisted one the provider's."""
    provider = _provider_with(
        observation_sensor_keys_by_type={
            HydroMeasurementType.WATER_LEVEL: frozenset({"value", "level_state"})
        }
    )

    assert provider.sensor_keys(HydroMeasurementType.WATER_LEVEL) == {
        "value",
        "level_state",
    }
    assert provider.sensor_keys(HydroMeasurementType.DISCHARGE) == {
        "value",
        "change_1d",
    }


def test_niwis_sensor_keys_are_unchanged() -> None:
    """Test NIWIS still gets every sensor for every type."""
    for measurement_type in HydroMeasurementType:
        assert NIWIS_PROVIDER.sensor_keys(measurement_type) is None


def test_pegelonline_discharge_has_no_level_state_key() -> None:
    """Test the by-type map takes the MNW/MHW key off discharge."""
    water_level = PEGELONLINE_PROVIDER.sensor_keys(HydroMeasurementType.WATER_LEVEL)
    discharge = PEGELONLINE_PROVIDER.sensor_keys(HydroMeasurementType.DISCHARGE)

    assert "level_state" in water_level
    assert discharge == water_level - {"level_state"}


# --- Hub'Eau -----------------------------------------------------------------


def test_hubeau_definition() -> None:
    """Test the values the Hub'Eau entries are built on."""
    assert HUBEAU_PROVIDER.id == "hubeau"
    assert HUBEAU_PROVIDER.name == "Hub'Eau"
    assert HUBEAU_PROVIDER.update_interval == timedelta(minutes=30)
    assert HUBEAU_PROVIDER.measurement_types == frozenset(
        {
            HydroMeasurementType.WATER_LEVEL,
            HydroMeasurementType.DISCHARGE,
            HydroMeasurementType.GROUNDWATER_LEVEL,
        }
    )


def test_hubeau_sensor_keys_are_real_sensors_a_raw_series_can_fill() -> None:
    """Test no NIWIS classification or reference statistic is offered."""
    from custom_components.hydro_monitor.sensor import SENSOR_DESCRIPTIONS

    keys = HUBEAU_PROVIDER.observation_sensor_keys

    assert keys == {
        "value",
        "change_1h",
        "change_1d",
        "change_7d",
        "trend_state",
        "maximum_30d",
        "minimum_30d",
        "last_measurement",
        "measurement_age",
        "percentile_rank",
        "history_class",
    }
    assert keys <= {description.key for description in SENSOR_DESCRIPTIONS}
    # Hub'Eau has no MNW/MHW state (that is PEGELONLINE's).
    assert "level_state" not in keys


def test_hubeau_errors_are_provider_errors() -> None:
    """Test generic code can catch Hub'Eau failures as ProviderError."""
    from custom_components.hydro_monitor.providers.hubeau.api import (
        HubeauConnectionError,
        HubeauError,
        HubeauResponseError,
    )

    for error in (HubeauError, HubeauConnectionError, HubeauResponseError):
        assert issubclass(error, ProviderError)


def test_create_hubeau_catalog_and_fetcher() -> None:
    """Test the provider creates its own catalog and fetcher."""
    from custom_components.hydro_monitor.providers.hubeau.catalog import HubeauCatalog
    from custom_components.hydro_monitor.providers.hubeau.fetcher import (
        HubeauObservationFetcher,
    )

    assert HUBEAU_PROVIDER.create_catalog is HubeauCatalog

    station = HydroStation(
        provider="hubeau",
        station_id="A060005050",
        name="Le Rhin",
        measurement_types=(HydroMeasurementType.WATER_LEVEL,),
    )
    with patch(
        "custom_components.hydro_monitor.providers.hubeau.provider.async_get_clientsession"
    ):
        fetcher = HUBEAU_PROVIDER.create_fetcher(
            MagicMock(), station, HydroMeasurementType.WATER_LEVEL
        )

    assert isinstance(fetcher, HubeauObservationFetcher)
    assert fetcher.station is station


@pytest.mark.asyncio
async def test_hubeau_get_station_maps_the_response() -> None:
    """Test a station is loaded by code through the client and mapper."""
    from tests import hubeau_fixtures as fixtures

    raw = next(s for s in fixtures.stations() if s["code_station"] == fixtures.KEHL)

    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.provider.async_get_clientsession"
        ),
        patch(
            "custom_components.hydro_monitor.providers.hubeau.provider.HubeauClient"
        ) as client,
    ):
        client.return_value.async_get_station = MagicMock(
            side_effect=lambda code: _awaitable(raw)
        )

        station = await HUBEAU_PROVIDER.get_station(MagicMock(), fixtures.KEHL)

    assert station.provider == "hubeau"
    assert station.station_id == fixtures.KEHL
    assert station.country_code == "FR"
    client.return_value.async_get_station.assert_called_once_with(fixtures.KEHL)
