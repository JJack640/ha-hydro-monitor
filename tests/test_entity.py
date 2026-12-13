"""Tests for Hydro Monitor entities."""

from datetime import date
from unittest.mock import MagicMock

import pytest

from custom_components.hydro_monitor.coordinator import HydroMonitorCoordinator
from custom_components.hydro_monitor.models import (
    HydroDatedExtreme,
    HydroDeciles,
    HydroDerivedValue,
    HydroLowWaterBoundaries,
    HydroMeasurementType,
    HydroObservation,
    HydroStation,
)
from custom_components.hydro_monitor.sensor import (
    SENSOR_DESCRIPTIONS,
    HydroObservationSensor,
)
from custom_components.hydro_monitor.sensor_glossary import sensor_description


def _description(key: str):
    """Return one sensor description by key."""
    return next(
        description for description in SENSOR_DESCRIPTIONS if description.key == key
    )


def _attrs(sensor: HydroObservationSensor) -> dict:
    """Return a sensor's extra_state_attributes with the glossary 'description' stripped.

    The glossary description is covered by its own dedicated test
    (test_extra_state_attributes_carry_glossary_description); stripping it
    here keeps the other attribute-shape tests focused on their own
    concerns and independent of the exact glossary wording.
    """
    attrs = sensor.extra_state_attributes
    assert attrs is not None
    return {key: value for key, value in attrs.items() if key != "description"}


def _observation() -> HydroObservation:
    """Create a representative observation."""
    return HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
        quality_flag="A",
        sample_count=29,
    )


def _station() -> HydroStation:
    """Create a representative station."""
    return HydroStation(
        provider="niwis",
        station_id="DEGM_DEBY83614",
        name="NBS-H/W KB 11/1",
        measurement_types=(HydroMeasurementType.GROUNDWATER_LEVEL,),
        latitude=50.203686,
        longitude=9.621822,
        country_code="DEBY",
        locality="Obersinn",
        waterbody=None,
        waterbody_code=None,
        waterbody_position=None,
        catchment_area_km2=None,
        elevation_ground=233.3,
        gauge_zero_elevation=None,
        elevation_system="DHHN12",
        hydrogeological_region="Spessart",
        hydrogeological_region_code="6201",
        station_type="W",
        operator="WWA AB",
        institution="LFU BY",
        license_name="cc-by/4.0",
        source_url="https://example.org",
        remarks="Test station",
        historical_low_discharge=None,
        historical_low_discharge_date=None,
        historical_low_water_level=None,
        historical_low_water_level_date=None,
    )


def test_primary_sensor_extra_state_attributes() -> None:
    """Test primary sensor exposes station metadata."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = _observation()
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=SENSOR_DESCRIPTIONS[0],
    )

    attributes = sensor.extra_state_attributes

    assert attributes["provider"] == "niwis"
    assert attributes["station_id"] == "DEGM_DEBY83614"
    assert attributes["quality_flag"] == "A"
    assert attributes["sample_count"] == 29
    assert attributes["observed_on"] == "2026-07-15"
    assert attributes["latitude"] == pytest.approx(50.203686)
    assert attributes["longitude"] == pytest.approx(9.621822)


def test_low_water_class_sensor_exposes_official_error_message() -> None:
    """Test that the low-water class sensor surfaces NIWIS's error message."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
        low_water_class=None,
        low_water_class_raw=None,
        low_water_class_error="Zu viele Fehlwerte im Referenzzeitraum",
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("low_water_class"),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {
        "raw_value": None,
        "error": "Zu viele Fehlwerte im Referenzzeitraum",
    }


def test_low_water_class_sensor_exposes_raw_value_for_unmapped_label() -> None:
    """Test that an unrecognized NIWIS label is surfaced via raw_value."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
        low_water_class=None,
        low_water_class_raw="irgendwas",
        low_water_class_error=None,
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("low_water_class"),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {
        "raw_value": "irgendwas",
        "error": None,
    }


def test_official_development_7d_sensor_exposes_official_error_message() -> None:
    """Test that the development-7d sensor surfaces NIWIS's error message."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        official_development_7d=None,
        official_development_7d_raw=None,
        official_development_7d_error="Zu viele Fehlwerte im Referenzzeitraum",
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("official_development_7d"),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {
        "raw_value": None,
        "error": "Zu viele Fehlwerte im Referenzzeitraum",
    }


def test_official_development_7d_sensor_becomes_unavailable_when_not_supported() -> None:
    """Test that the sensor auto-hides for measurement types without this quantity.

    Groundwater/spring-discharge coordinators never fetch this quantity, so
    the model field stays at its None default and the entity should behave
    exactly as if the fetch had failed: unavailable, not an error state.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("official_development_7d"),
    )

    assert sensor.native_value is None
    assert sensor.available is False


def test_static_boundary_sensor_exposes_error() -> None:
    """Test that a static-boundary sensor surfaces its own error, not the 366-row array."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
        boundaries=HydroLowWaterBoundaries(static_error="static down"),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("boundary_static_extremely_low"),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {"error": "static down"}


def test_dynamic_boundary_sensor_exposes_error_and_reference_date() -> None:
    """Test that a dynamic-boundary sensor surfaces its error and reference date."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=608.07,
        unit="m. ü. NHN",
        observed_on=date(2026, 7, 15),
        boundaries=HydroLowWaterBoundaries(
            dynamic_thresholds=(24.3, 26.0, 33.6),
            dynamic_unit="m³/s",
            dynamic_reference_date=date(2026, 7, 15),
        ),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("boundary_dynamic_extremely_low"),
    )

    assert sensor.native_value == pytest.approx(24.3)
    assert _attrs(sensor) == {
        "error": None,
        "reference_date": "2026-07-15",
    }


def test_decile_sensor_exposes_error_and_reference_date() -> None:
    """Test that a decile sensor surfaces its error and reference date."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        deciles=HydroDeciles(
            thresholds=(
                10.0,
                12.0,
                14.0,
                16.0,
                18.0,
                20.0,
                22.0,
                24.0,
                26.0,
                28.0,
                30.0,
            ),
            unit="m³/s",
            reference_date=date(2026, 7, 15),
        ),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("decile_p50"),
    )

    assert sensor.native_value == pytest.approx(20.0)
    assert _attrs(sensor) == {
        "error": None,
        "reference_date": "2026-07-15",
    }


_HISTORICAL_STATISTIC_SHAPED_KEYS = [
    "mq",
    "mnq",
    "mw",
    "mnw",
    "nq",
    "median_q",
    "nw",
    "median_w",
    "min_q_calendar_day",
    "median_q_calendar_day",
    "max_q_calendar_day",
    "median_w_calendar_day",
    "sum_d",
    "sum_v",
    "days_below_glw",
    "depth_below_ground",
]
# nm7q/nm30q are deliberately excluded: since Sprint 7 they also carry
# occurred_from/occurred_to attributes (see
# test_dated_extreme_sensor_exposes_error/_reports_value below), so they no
# longer share this simple {"error": ...}-only shape.


@pytest.mark.parametrize("key", _HISTORICAL_STATISTIC_SHAPED_KEYS)
def test_historical_statistic_sensor_exposes_error(key: str) -> None:
    """Test that a historical-statistic-shaped sensor surfaces its own error."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        **{key: HydroDerivedValue(error="mq down")},
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {"error": "mq down"}


@pytest.mark.parametrize("key", _HISTORICAL_STATISTIC_SHAPED_KEYS)
def test_historical_statistic_sensor_reports_value(key: str) -> None:
    """Test that a historical-statistic-shaped sensor reports its numeric value."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        **{key: HydroDerivedValue(value=46.41388, unit="m³/s", error=None)},
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.native_value == pytest.approx(46.41388)
    assert _attrs(sensor) == {"error": None}


@pytest.mark.parametrize("key", ["nm7q", "nm30q"])
def test_dated_extreme_sensor_exposes_error(key: str) -> None:
    """Test that nm7q/nm30q surface their own error, plus null occurrence dates."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        **{key: HydroDerivedValue(error="nm7q down")},
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {
        "error": "nm7q down",
        "occurred_from": None,
        "occurred_to": None,
    }


@pytest.mark.parametrize("key", ["nm7q", "nm30q"])
def test_dated_extreme_sensor_reports_value_and_occurrence(key: str) -> None:
    """Test that nm7q/nm30q report their value plus the date range it occurred in."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        **{
            key: HydroDerivedValue(value=15.26, unit="m³/s", error=None),
            f"{key}_dated": HydroDatedExtreme(
                value=15.26,
                unit="m³/s",
                occurred_from=date(2026, 7, 15),
                occurred_to=date(2026, 7, 21),
                raw_label="15.26 (15.07.2026-21.07.2026)",
            ),
        },
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.native_value == pytest.approx(15.26)
    assert _attrs(sensor) == {
        "error": None,
        "occurred_from": "2026-07-15",
        "occurred_to": "2026-07-21",
    }


@pytest.mark.parametrize(
    ("key", "stat_key"),
    [
        ("percent_of_mq", "mq"),
        ("percent_of_mnq", "mnq"),
        ("percent_of_mw", "mw"),
        ("percent_of_mnw", "mnw"),
    ],
)
def test_percent_of_statistic_sensor_exposes_error(key: str, stat_key: str) -> None:
    """Test that a %-of-statistic sensor surfaces the underlying statistic's error."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
        **{stat_key: HydroDerivedValue(error="stat down")},
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.native_value is None
    assert _attrs(sensor) == {"error": "stat down"}


@pytest.mark.parametrize(
    "key",
    [
        "low_water_class",
        "official_development_7d",
        "below_glw",
        "boundary_static_extremely_low",
        "boundary_dynamic_extremely_low",
        "nm7q",
        "mq",
        "nq",
        "min_q_calendar_day",
        "sum_d",
        "days_below_glw",
        "depth_below_ground",
        "percent_of_mq",
        "decile_p50",
    ],
)
def test_extra_state_attributes_carry_glossary_description(key: str) -> None:
    """Test that official NIWIS derived-quantity sensors explain themselves.

    Their names mirror NIWIS's own abbreviations (MQ, GlW, ...), which
    aren't self-explanatory, and Home Assistant has no per-entity tooltip
    mechanism -- so every such sensor's "more info" attributes carry a
    plain-language `description` in the configured language.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.DISCHARGE,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
    )
    coordinator.last_update_success = True
    coordinator.hass = MagicMock()
    coordinator.hass.config.language = "de"

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    attrs = sensor.extra_state_attributes
    assert attrs is not None
    assert attrs["description"] == sensor_description(key, "de")
    assert attrs["description"]


@pytest.mark.parametrize(
    ("measurement_type", "expected_name"),
    [
        (HydroMeasurementType.DISCHARGE, "Discharge"),
        (HydroMeasurementType.WATER_LEVEL, "Water level"),
        (HydroMeasurementType.GROUNDWATER_LEVEL, "Groundwater level"),
        (HydroMeasurementType.SPRING_DISCHARGE, "Spring discharge"),
    ],
)
def test_device_model_includes_measurement_type(
    measurement_type: HydroMeasurementType, expected_name: str
) -> None:
    """Test that the device model distinguishes same-station, different-type devices.

    A station offering multiple measurement types (e.g. discharge and water
    level) creates one Home Assistant device per type, sharing the same
    station name -- without this, their device pages would be
    indistinguishable in the "Device info" card.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = measurement_type
    coordinator.data = _observation()
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["model"] == f"Hydrological monitoring station ({expected_name})"


@pytest.mark.parametrize(
    ("configured_language", "expected_model"),
    [
        ("de", "Hydrologische Messstelle (Abfluss)"),
        ("de-DE", "Hydrologische Messstelle (Abfluss)"),
        ("en", "Hydrological monitoring station (Discharge)"),
        ("fr", "Station de mesure hydrologique (Débit)"),
        ("fr-FR", "Station de mesure hydrologique (Débit)"),
        ("es", "Hydrological monitoring station (Discharge)"),  # not translated
    ],
)
def test_device_model_localizes_to_configured_language(
    configured_language: str, expected_model: str
) -> None:
    """Test that the device model follows Home Assistant's configured language.

    Unlike entity names, device name/model text has no translation_key
    mechanism, so it must be resolved manually against hass.config.language.
    Region-qualified codes (de-DE) and unsupported languages (fr) both fall
    back sensibly (to the base language and to English respectively).
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = _observation()
    coordinator.last_update_success = True
    coordinator.hass = MagicMock()
    coordinator.hass.config.language = configured_language

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["model"] == expected_model


def test_device_model_defaults_to_english_without_hass() -> None:
    """Test the fallback for test doubles / edge cases without a real hass."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = _observation()
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["model"] == "Hydrological monitoring station (Discharge)"


@pytest.mark.parametrize(
    ("measurement_type", "expected_name"),
    [
        (HydroMeasurementType.DISCHARGE, "Discharge"),
        (HydroMeasurementType.WATER_LEVEL, "Water level"),
        (HydroMeasurementType.GROUNDWATER_LEVEL, "Groundwater level"),
        (HydroMeasurementType.SPRING_DISCHARGE, "Spring discharge"),
    ],
)
def test_device_name_includes_measurement_type(
    measurement_type: HydroMeasurementType, expected_name: str
) -> None:
    """Test that the device name itself distinguishes same-station, different-type devices.

    Unlike the device model (only visible on the device page's "Device
    info" card), the device name is what's actually shown in flat,
    multi-device contexts -- entity lists, history-graph legends, map
    card labels, notifications, the logbook -- since every Hydro Monitor
    entity uses has_entity_name and inherits its displayed name from the
    device. Without this, two same-station devices are genuinely
    indistinguishable there, not just cosmetically repetitive.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = measurement_type
    coordinator.data = _observation()
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["name"] == f"NBS-H/W KB 11/1 – {expected_name}"


@pytest.mark.parametrize(
    ("configured_language", "expected_name"),
    [
        ("de", "NBS-H/W KB 11/1 – Abfluss"),
        ("de-DE", "NBS-H/W KB 11/1 – Abfluss"),
        ("en", "NBS-H/W KB 11/1 – Discharge"),
        ("fr", "NBS-H/W KB 11/1 – Débit"),
        ("es", "NBS-H/W KB 11/1 – Discharge"),  # not translated
    ],
)
def test_device_name_localizes_to_configured_language(
    configured_language: str, expected_name: str
) -> None:
    """Test that the device name follows Home Assistant's configured language.

    Unlike entity names, device name text has no translation_key
    mechanism, so it must be resolved manually against hass.config.language.
    Region-qualified codes (de-DE) and unsupported languages (fr) both fall
    back sensibly (to the base language and to English respectively).
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = _observation()
    coordinator.last_update_success = True
    coordinator.hass = MagicMock()
    coordinator.hass.config.language = configured_language

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["name"] == expected_name


def test_device_name_defaults_to_english_without_hass() -> None:
    """Test the fallback for test doubles / edge cases without a real hass."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.DISCHARGE
    coordinator.data = _observation()
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("value"),
    )

    assert sensor.device_info is not None
    assert sensor.device_info["name"] == "NBS-H/W KB 11/1 – Discharge"


@pytest.mark.parametrize(
    ("key", "measurement_type"),
    [
        ("mq", HydroMeasurementType.WATER_LEVEL),
        ("mnq", HydroMeasurementType.GROUNDWATER_LEVEL),
        ("mw", HydroMeasurementType.DISCHARGE),
        ("mnw", HydroMeasurementType.SPRING_DISCHARGE),
        ("percent_of_mq", HydroMeasurementType.GROUNDWATER_LEVEL),
        ("percent_of_mw", HydroMeasurementType.SPRING_DISCHARGE),
        ("depth_below_ground", HydroMeasurementType.DISCHARGE),
    ],
)
def test_enabled_by_default_sensor_stays_disabled_on_inapplicable_type(
    key: str, measurement_type: HydroMeasurementType
) -> None:
    """Test that an enabled-by-default sensor never enables on a type it can't apply to.

    Every HydroObservationSensor description is instantiated for every
    device regardless of measurement type (sensor.py's async_setup_entry),
    with irrelevant ones simply staying permanently "unavailable" -- so
    naively enabling e.g. MQ by default would also enable it, uselessly,
    on a groundwater device. The entity_registry_enabled_default override
    must catch this even though the description's own static default is
    True.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = measurement_type
    coordinator.data = HydroObservation(
        measurement_type=measurement_type,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.entity_registry_enabled_default is False


@pytest.mark.parametrize(
    ("key", "measurement_type"),
    [
        ("mq", HydroMeasurementType.DISCHARGE),
        ("mw", HydroMeasurementType.WATER_LEVEL),
        ("percent_of_mnw", HydroMeasurementType.WATER_LEVEL),
        ("depth_below_ground", HydroMeasurementType.GROUNDWATER_LEVEL),
    ],
)
def test_enabled_by_default_sensor_stays_enabled_on_applicable_type(
    key: str, measurement_type: HydroMeasurementType
) -> None:
    """Test that the override doesn't suppress the default on a type it does apply to."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = measurement_type
    coordinator.data = HydroObservation(
        measurement_type=measurement_type,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )

    assert sensor.entity_registry_enabled_default is True


def test_disabled_by_default_sensor_stays_disabled_regardless_of_type() -> None:
    """Test that the override never *enables* something disabled by default.

    boundary_static_extremely_low applies to all four measurement types
    (no gating entry in _KEY_MEASUREMENT_TYPES) and is disabled by default
    -- confirms the override purely narrows, never widens, a description's
    own default.
    """
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = HydroMeasurementType.GROUNDWATER_LEVEL
    coordinator.data = HydroObservation(
        measurement_type=HydroMeasurementType.GROUNDWATER_LEVEL,
        value=10.5,
        unit="m³/s",
        observed_on=date(2026, 7, 15),
    )
    coordinator.last_update_success = True

    sensor = HydroObservationSensor(
        coordinator=coordinator,
        description=_description("boundary_static_extremely_low"),
    )

    assert sensor.entity_registry_enabled_default is False


def _trend_sensor(
    key: str,
    measurement_type: HydroMeasurementType,
    observation: HydroObservation | None,
) -> HydroObservationSensor:
    """Create a trend sensor around a mocked coordinator."""
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = _station()
    coordinator.measurement_type = measurement_type
    coordinator.data = observation
    coordinator.last_update_success = True

    return HydroObservationSensor(
        coordinator=coordinator,
        description=_description(key),
    )


def test_trend_icon_follows_the_measurement_scale() -> None:
    """Test the discharge icon follows the relative change, not "mm".

    Before the fix the icon was derived from the displayed value in "mm", so
    every fall of more than 0.025 m³/s was the strongest arrow.
    """
    observation = HydroObservation(
        HydroMeasurementType.DISCHARGE,
        15.3,
        "m³/s",
        date(2026, 10, 23),
        change_1d=-0.5,
        change_7d=-2.5,
    )

    seven_days = _trend_sensor("change_7d", HydroMeasurementType.DISCHARGE, observation)
    one_day = _trend_sensor("change_1d", HydroMeasurementType.DISCHARGE, observation)

    # 7 days: -2.5 of 17.8 = -14 % (moderate); 1 day: -0.5 of 15.8 = -3 % (thin)
    assert seven_days.native_value == -2.5
    assert seven_days.native_unit_of_measurement == "m³/s"
    assert seven_days.icon == "mdi:arrow-down"
    assert one_day.icon == "mdi:arrow-down-thin"


def test_groundwater_trend_sensor_is_unchanged() -> None:
    """Test the groundwater trend keeps its millimetre value, unit and icon."""
    observation = HydroObservation(
        HydroMeasurementType.GROUNDWATER_LEVEL,
        608.07,
        "m. ü. NHN",
        date(2026, 7, 15),
        change_1d=0.003,
        change_7d=-0.021,
    )

    sensor = _trend_sensor(
        "change_7d", HydroMeasurementType.GROUNDWATER_LEVEL, observation
    )

    assert sensor.native_value == -21
    assert sensor.native_unit_of_measurement == "mm"
    assert sensor.icon == "mdi:arrow-down"


def test_trend_icon_without_data_is_neutral() -> None:
    """Test the icon of a trend sensor before the first update."""
    sensor = _trend_sensor("change_7d", HydroMeasurementType.DISCHARGE, None)

    assert sensor.icon == "mdi:trending-neutral"


def _level_state_sensor(observation: HydroObservation | None) -> HydroObservationSensor:
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = HydroStation(
        provider="pegelonline",
        station_id="u1",
        name="Kaub",
        measurement_types=(HydroMeasurementType.WATER_LEVEL,),
    )
    coordinator.measurement_type = HydroMeasurementType.WATER_LEVEL
    coordinator.data = observation
    coordinator.last_update_success = True

    return HydroObservationSensor(
        coordinator=coordinator, description=_description("level_state")
    )


def test_level_state_sensor_description() -> None:
    """Test the MNW/MHW sensor is an enum that only PEGELONLINE gets."""
    from homeassistant.components.sensor import SensorDeviceClass

    description = _description("level_state")

    assert description.device_class is SensorDeviceClass.ENUM
    assert description.options == ["low", "normal", "high"]
    assert description.providers == frozenset({"pegelonline"})
    assert description.unit_fn(_observation()) is None
    assert description.value_fn(_observation()) is None


def test_level_state_sensor_value_and_attributes() -> None:
    """Test state, the service's raw word, and the glossary text."""
    observation = HydroObservation(
        HydroMeasurementType.WATER_LEVEL,
        27.0,
        "cm",
        date(2026, 10, 23),
        level_state="low",
        level_state_raw="low",
    )

    sensor = _level_state_sensor(observation)

    assert sensor.native_value == "low"
    attributes = sensor.extra_state_attributes
    assert attributes["raw_value"] == "low"
    assert attributes["error"] is None
    assert "MNW" in attributes["description"]


def test_level_state_sensor_keeps_the_unusable_raw_value() -> None:
    """Test "unknown" is no state, but the raw word is shown for diagnosis."""
    observation = HydroObservation(
        HydroMeasurementType.WATER_LEVEL,
        27.0,
        "m+NN",
        date(2026, 10, 23),
        level_state=None,
        level_state_raw="unknown",
    )

    sensor = _level_state_sensor(observation)

    assert sensor.native_value is None
    assert sensor.available is False
    assert sensor.extra_state_attributes["raw_value"] == "unknown"


def test_level_state_sensor_shows_a_fetch_error() -> None:
    """Test a failed request surfaces on the sensor like the NIWIS extras."""
    observation = HydroObservation(
        HydroMeasurementType.WATER_LEVEL,
        27.0,
        "cm",
        date(2026, 10, 23),
        level_state_error="flaky",
    )

    assert _level_state_sensor(observation).extra_state_attributes["error"] == "flaky"


@pytest.mark.parametrize("language", ["en", "de", "fr"])
def test_level_state_is_translated(language: str) -> None:
    """Test the sensor name and every state exist in both languages."""
    import json
    from pathlib import Path

    path = (
        Path(__file__).resolve().parent.parent
        / "custom_components/hydro_monitor/translations"
        / f"{language}.json"
    )
    entry = json.loads(path.read_text("utf-8"))["entity"]["sensor"]["level_state"]

    assert entry["name"]
    assert set(entry["state"]) == {"low", "normal", "high"}
    assert all(entry["state"].values())


@pytest.mark.parametrize("language", ["en", "de", "fr"])
def test_level_state_has_a_glossary_entry(language: str) -> None:
    """Test the explanation exists in both languages."""
    assert sensor_description("level_state", language)


# --- the station's own history (percentile rank and class) -------------------------------


def _history_observation(value: float | None, with_reference: bool = True, error=None):
    from custom_components.hydro_monitor.providers.hubeau.mapper import (
        reference_from_hubeau,
    )
    from tests import hubeau_fixtures as hubeau_fixtures

    reference = None

    if with_reference:
        reference, _ = reference_from_hubeau(
            hubeau_fixtures.obs_elab("HIXnJ"),
            HydroMeasurementType.WATER_LEVEL,
            "HIXnJ",
        )

    return HydroObservation(
        HydroMeasurementType.WATER_LEVEL,
        value,
        "cm",
        date(2026, 11, 29),
        reference=reference,
        reference_error=error,
    )


def _history_sensor(key: str, observation: HydroObservation) -> HydroObservationSensor:
    coordinator = MagicMock(spec=HydroMonitorCoordinator)
    coordinator.station = HydroStation(
        provider="hubeau",
        station_id="A061005051",
        name="Le Rhin",
        measurement_types=(HydroMeasurementType.WATER_LEVEL,),
    )
    coordinator.measurement_type = HydroMeasurementType.WATER_LEVEL
    coordinator.data = observation
    coordinator.last_update_success = True
    coordinator.hass = None

    return HydroObservationSensor(coordinator=coordinator, description=_description(key))


def test_the_rank_and_the_class_place_the_value_in_the_history() -> None:
    low = _history_observation(118.1)  # late November 2026: low water

    rank = _history_sensor("percentile_rank", low)
    history_class = _history_sensor("history_class", low)

    assert rank.native_value < 5
    assert rank.native_unit_of_measurement == "%"
    assert rank.available
    assert history_class.native_value == "very_low"
    assert history_class.native_unit_of_measurement is None
    assert _history_sensor("history_class", _history_observation(149.6)).native_value == (
        "normal"
    )
    assert _history_sensor("history_class", _history_observation(900.0)).native_value == (
        "extreme"
    )


def test_without_a_history_or_a_value_there_is_no_rank() -> None:
    for observation in (
        _history_observation(118.1, with_reference=False),
        _history_observation(None),
    ):
        for key in ("percentile_rank", "history_class"):
            sensor = _history_sensor(key, observation)

            assert sensor.native_value is None
            assert not sensor.available


def test_the_attributes_describe_the_history() -> None:
    attrs = _history_sensor("percentile_rank", _history_observation(118.1)).extra_state_attributes

    assert attrs["reference_status"] == "ready"
    assert attrs["reference_quantity"] == "HIXnJ"
    assert attrs["reference_days"] == 5016
    assert attrs["reference_years"] == 13.7
    assert attrs["reference_start"].startswith("2013")
    assert attrs["reference_maximum_date"] == "2021-07-17"
    assert attrs["reliable_up_to_percentile"] == 99.5
    assert attrs["excluded_values"] == 64
    assert attrs["reference_error"] is None
    assert "Q95" in attrs["description"]  # the glossary warns about the reading


def test_the_attributes_say_when_the_history_is_still_being_calculated() -> None:
    attrs = _history_sensor(
        "history_class", _history_observation(118.1, with_reference=False)
    ).extra_state_attributes

    assert attrs["reference_status"] == "calculating"
    assert attrs["reference_error"] is None


def test_the_attributes_say_why_there_is_no_history() -> None:
    attrs = _history_sensor(
        "percentile_rank",
        _history_observation(
            118.1, with_reference=False, error="only 1079 usable daily values"
        ),
    ).extra_state_attributes

    assert attrs["reference_status"] == "unavailable"
    assert attrs["reference_error"] == "only 1079 usable daily values"


def test_the_new_sensors_are_translated_in_both_languages() -> None:
    import json
    from pathlib import Path

    from custom_components.hydro_monitor.providers.reference import HISTORY_CLASS_OPTIONS

    folder = Path(__file__).resolve().parent.parent / "custom_components" / "hydro_monitor" / "translations"

    for language in ("en", "de", "fr"):
        sensors = json.loads((folder / f"{language}.json").read_text("utf-8"))["entity"]["sensor"]

        assert sensors["trend_1_hour"]["name"]
        assert sensors["percentile_rank"]["name"]
        assert sensors["history_class"]["name"]
        assert set(sensors["history_class"]["state"]) == set(HISTORY_CLASS_OPTIONS)


def test_the_glossary_explains_the_new_sensors_in_both_languages() -> None:
    for key in ("percentile_rank", "history_class"):
        for language in ("en", "de", "fr"):
            assert len(sensor_description(key, language)) > 100
