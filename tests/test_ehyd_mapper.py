"""Tests for the eHYD mappers, on the real captures."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.ehyd import mapper
from custom_components.hydro_monitor.providers.ehyd.mapper import (
    delivers_now,
    measurement_type_of,
    observation_from_ehyd,
    reading_from_ehyd,
    station_from_ehyd,
    station_number,
)
from tests import ehyd_fixtures as fixtures

DISCHARGE = HydroMeasurementType.DISCHARGE
WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL


@pytest.fixture(autouse=True)
def captured_clock(monkeypatch):
    """Judge freshness at the time of the captures."""
    monkeypatch.setattr(mapper, "_now", lambda: fixtures.CAPTURED_AT)


def _surface(hzbnr: int) -> dict:
    return fixtures.row(fixtures.surface(), hzbnr)


def _gw(hzbnr: int) -> dict:
    return fixtures.row(fixtures.groundwater(), hzbnr)


# --- stations ----------------------------------------------------------------


def test_a_gauge_becomes_a_station() -> None:
    station = station_from_ehyd(_surface(fixtures.BANGS), DISCHARGE, 12.3)

    assert station.provider == "ehyd"
    assert station.station_id == "200014"
    assert station.name == "Bangs"
    assert station.measurement_types == (DISCHARGE,)
    assert station.country_code == "AT"
    assert station.waterbody == "Rhein"
    assert station.latitude == pytest.approx(47.274, abs=0.001)
    assert station.longitude == pytest.approx(9.535, abs=0.001)
    assert station.distance_km == 12.3
    assert station.locality is None
    assert station.source_url.startswith("https://vowis.vorarlberg.at/")


def test_the_data_are_credited_to_the_ministry_and_the_state_service() -> None:
    """Test CC BY: the publisher and the service the reading comes from are named."""
    station = station_from_ehyd(_surface(fixtures.BANGS), DISCHARGE)

    assert station.institution == "BMLUK · Vorarlberg"
    assert station.operator == "Vorarlberg"
    assert station.license_name == "CC BY 4.0"


def test_a_groundwater_station_has_its_state_as_locality() -> None:
    station = station_from_ehyd(_gw(fixtures.ACHAU), GROUNDWATER)

    assert station.name == "Achau, Br"
    assert station.locality == "Niederösterreich"
    assert station.institution == "BMLUK · Niederösterreich"
    assert station.waterbody is None
    assert station.measurement_types == (GROUNDWATER,)


def test_a_vienna_groundwater_station_has_no_state() -> None:
    """Test the five stations without a state are still credited."""
    row = next(r for r in fixtures.groundwater() if r["properties"]["bundesland"] is None)

    station = station_from_ehyd(row, GROUNDWATER)

    assert station.locality is None
    assert station.institution == "BMLUK · Hydrographische Landesdienste"


def test_a_bare_row_still_maps() -> None:
    station = station_from_ehyd({"properties": {"hzbnr": 5}}, DISCHARGE)

    assert station.station_id == "5" and station.name == "5"
    assert station.latitude is None and station.longitude is None
    assert station.source_url is None


def test_the_station_number_is_text() -> None:
    assert station_number(_surface(fixtures.BANGS)) == "200014"
    assert station_number({"properties": {}}) is None
    assert station_number({}) is None


# --- what a row measures ----------------------------------------------------------


def test_the_parameter_tells_discharge_from_water_level() -> None:
    discharge = _surface(fixtures.BANGS)
    level = _surface(fixtures.OBERTRUM)

    assert measurement_type_of(discharge, groundwater=False) is DISCHARGE
    assert measurement_type_of(level, groundwater=False) is WATER_LEVEL
    assert measurement_type_of(_gw(fixtures.ACHAU), groundwater=True) is GROUNDWATER
    assert measurement_type_of({"properties": {"parameter": "X"}}, groundwater=False) is None


# --- readings -----------------------------------------------------------------


def test_a_discharge_reading() -> None:
    reading = reading_from_ehyd(_surface(fixtures.BANGS), groundwater=False)

    assert reading.value == 82.0
    assert reading.unit == "m³/s"
    # 20:35 +01:00 is 19:35 UTC.
    assert reading.timestamp == datetime(2026, 12, 10, 19, 35, tzinfo=UTC)
    assert reading.stale is False


def test_a_water_level_in_centimetres_and_a_lake_level_above_sea_level() -> None:
    cm = reading_from_ehyd(_surface(fixtures.OBERTRUM), groundwater=False)
    lake = reading_from_ehyd(
        next(
            r
            for r in fixtures.surface()
            if r["properties"]["einheit"] == "m ü.A"
        ),
        groundwater=False,
    )

    assert cm.unit == "cm" and cm.value == 127.0
    assert lake.unit == "m ü.A"
    assert 100 < lake.value < 500


def test_a_groundwater_reading_is_a_day_in_metres_above_sea_level() -> None:
    reading = reading_from_ehyd(_gw(fixtures.ACHAU), groundwater=True)

    assert reading.value == 171.16
    assert reading.unit == "m ü.A"
    assert reading.timestamp == datetime(2026, 12, 9, tzinfo=UTC)


def test_a_station_that_has_not_transmitted_lately_is_stale() -> None:
    stale = next(r for r in fixtures.groundwater() if r["properties"]["transp"])

    assert reading_from_ehyd(stale, groundwater=True).stale is True
    assert reading_from_ehyd(_gw(fixtures.ACHAU), groundwater=True).stale is False


def test_a_gauge_without_a_value_has_no_reading() -> None:
    row = next(r for r in fixtures.surface() if r["properties"]["wert"] is None)

    reading = reading_from_ehyd(row, groundwater=False)

    assert reading.value is None and reading.timestamp is None and reading.unit is None


@pytest.mark.parametrize("value", [None, "x", float("nan"), ""])
def test_unusable_values_are_no_reading(value: object) -> None:
    row = {"properties": {"wert": value, "zeitpunkt": "2026-12-10T10:00:00+01:00"}}

    assert reading_from_ehyd(row, groundwater=False).value is None


# --- which stations are offered ---------------------------------------------------------


def test_gauges_with_a_recent_value_are_offered() -> None:
    assert delivers_now(_surface(fixtures.BANGS), groundwater=False)


def test_gauges_without_a_value_or_with_an_old_one_are_not() -> None:
    silent = [r for r in fixtures.surface() if r["properties"]["wert"] is None]
    assert len(silent) == 2
    assert not any(delivers_now(r, groundwater=False) for r in silent)

    old = {
        "properties": {
            "wert": 5,
            "zeitpunkt": (fixtures.CAPTURED_AT - timedelta(hours=25)).isoformat(),
        }
    }
    assert not delivers_now(old, groundwater=False)


def test_groundwater_needs_a_value_of_the_last_week_that_is_not_stale() -> None:
    stale = [r for r in fixtures.groundwater() if r["properties"]["transp"]]
    assert len(stale) == 2
    assert not any(delivers_now(r, groundwater=True) for r in stale)
    assert delivers_now(_gw(fixtures.ACHAU), groundwater=True)

    eight_days_old = {
        "properties": {
            "wert": 100.0,
            "zeitpunkt": (fixtures.CAPTURED_AT - timedelta(days=8)).date().isoformat(),
            "transp": False,
        }
    }
    assert not delivers_now(eight_days_old, groundwater=True)


# --- observations ---------------------------------------------------------------------


def _points(count: int, step: timedelta, start: float = 100.0, rise: float = 1.0):
    end = fixtures.CAPTURED_AT

    return [(end - step * (count - 1 - i), start + rise * i) for i in range(count)]


def test_the_newest_collected_reading_is_the_value() -> None:
    observation = observation_from_ehyd(
        DISCHARGE, _points(3, timedelta(minutes=30)), "m³/s"
    )

    assert observation.value == 102.0
    assert observation.unit == "m³/s"
    assert observation.observed_on == fixtures.CAPTURED_AT
    assert observation.sample_count == 3
    assert observation.quality_flag is None


def test_one_reading_gives_no_trend_yet() -> None:
    """Test a new entry: the value now, the trends once there is history."""
    observation = observation_from_ehyd(WATER_LEVEL, _points(1, timedelta(0)), "cm")

    assert observation.value == 100.0
    assert observation.change_1d is None and observation.change_7d is None
    assert observation.minimum_30d == observation.maximum_30d == 100.0


def test_trends_appear_as_history_grows() -> None:
    one_day = observation_from_ehyd(WATER_LEVEL, _points(48, timedelta(minutes=30)), "cm")
    three_days = observation_from_ehyd(WATER_LEVEL, _points(144, timedelta(minutes=30)), "cm")
    nine_days = observation_from_ehyd(WATER_LEVEL, _points(9 * 48, timedelta(minutes=30)), "cm")

    assert one_day.change_1d is None  # nothing before the last 24 hours yet
    assert three_days.change_1d is not None and three_days.change_7d is None
    assert nine_days.change_1d is not None and nine_days.change_7d is not None
    assert nine_days.change_7d > nine_days.change_1d > 0  # a steady rise


def test_daily_groundwater_points_fit_the_trend_windows() -> None:
    """Test one value a day still gives the 1-day and 7-day trend."""
    observation = observation_from_ehyd(
        GROUNDWATER, _points(9, timedelta(days=1), start=171.0, rise=0.1), "m ü.A"
    )

    assert observation.change_1d == pytest.approx(0.1)
    assert observation.change_7d == pytest.approx(0.7)


def test_there_is_no_hourly_trend() -> None:
    assert (
        observation_from_ehyd(
            DISCHARGE, _points(60, timedelta(minutes=1)), "m³/s"
        ).change_1h
        is None
    )


def test_a_stale_station_is_marked() -> None:
    observation = observation_from_ehyd(
        GROUNDWATER, _points(2, timedelta(days=1)), "m ü.A", stale=True
    )

    assert observation.quality_flag == "stale"


def test_no_readings_give_an_empty_observation() -> None:
    observation = observation_from_ehyd(DISCHARGE, [], "m³/s")

    assert observation.value is None and observation.sample_count == 0
