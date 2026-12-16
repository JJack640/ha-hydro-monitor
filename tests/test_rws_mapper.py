"""Tests for the Rijkswaterstaat mapper, on the real captures."""

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers import series
from custom_components.hydro_monitor.providers.rws import mapper
from tests import rws_fixtures as fixtures

LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
NOW = fixtures.CAPTURED_AT


@pytest.fixture(autouse=True)
def captured_clock(monkeypatch):
    """Judge the age of the captured readings at the time they were taken.

    The 1-hour trend needs a reading of the last three hours, which the
    captures stop being soon after the day they were made.
    """
    monkeypatch.setattr(series, "_now", lambda: NOW)
    monkeypatch.setattr(mapper, "_now", lambda: NOW)


def _groups(code: str, kind: str) -> list[dict]:
    return fixtures.series(code, kind)["WaarnemingenLijst"]


def _group(points: list[tuple[datetime, object]], datum: str = "NAP", quantity: str = "WATHTE", quality="00") -> dict:
    return {
        "Locatie": {"Code": "x"},
        "AquoMetadata": {
            "Grootheid": {"Code": quantity},
            "Hoedanigheid": {"Code": datum},
        },
        "MetingenLijst": [
            {
                "Tijdstip": when.isoformat(),
                "Meetwaarde": {"Waarde_Numeriek": value},
                "WaarnemingMetadata": {"Kwaliteitswaardecode": quality},
            }
            for when, value in points
        ],
    }


def test_points_of_a_real_series_are_sorted_and_plausible() -> None:
    group = mapper.pick_group(_groups(fixtures.LOBITH, "water_level"), LEVEL, now=NOW)

    points = mapper.points_of(group, LEVEL)

    assert len(points) > 400  # three days at 10 minutes
    assert points == sorted(points)
    assert all(timestamp.tzinfo is not None for timestamp, _ in points)
    assert 700 < points[-1][1] < 900  # centimetres above NAP


@pytest.mark.parametrize(
    ("value", "quality", "kept"),
    [
        (796.0, "00", True),
        (796.0, "25", True),
        (99999.0, "00", False),  # the service's "no value"
        (-999999999.0, "00", False),
        (796.0, "99", False),  # invalid
        (None, "00", False),
        ("not a number", "00", False),
    ],
)
def test_values_that_are_not_measurements_are_dropped(value, quality, kept) -> None:
    group = _group([(NOW, value)], quality=quality)

    assert bool(mapper.points_of(group, LEVEL)) is kept


def test_a_discharge_range_is_not_a_level_range() -> None:
    group = _group([(NOW, 12000.0)], quantity="Q")

    assert mapper.points_of(group, DISCHARGE)
    assert not mapper.points_of(group, LEVEL)


def test_a_group_with_a_broken_item_is_still_read() -> None:
    group = _group([(NOW, 5.0)])
    group["MetingenLijst"] += [None, {}, {"Tijdstip": "garbage", "Meetwaarde": {"Waarde_Numeriek": 1}}]

    assert mapper.points_of(group, LEVEL) == [(NOW, 5.0)]


def test_the_group_of_the_asked_quantity_is_picked() -> None:
    """Test an answer for both quantities does not mix them."""
    groups = fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"]

    level = mapper.pick_group(groups, LEVEL, now=NOW)
    discharge = mapper.pick_group(groups, DISCHARGE, now=NOW)

    assert level["AquoMetadata"]["Grootheid"]["Code"] == "WATHTE"
    assert discharge["AquoMetadata"]["Grootheid"]["Code"] == "Q"
    assert mapper.points_of(level, LEVEL)[-1][1] == 796.0
    assert mapper.points_of(discharge, DISCHARGE)[-1][1] == 1378.24


def test_a_current_group_beats_an_old_one() -> None:
    old = _group([(NOW - timedelta(days=900), 100.0)])
    current = _group([(NOW - timedelta(minutes=10), 200.0)], datum="TAW")

    assert mapper.pick_group([old, current], LEVEL, now=NOW) is current


def test_the_preferred_datum_wins_between_current_groups() -> None:
    """Test Maastricht: NAP and TAW are the same level 233 cm apart; NAP is used."""
    groups = fixtures.latest(fixtures.MAASTRICHT)["WaarnemingenLijst"]

    group = mapper.pick_group(groups, LEVEL, now=NOW)

    assert mapper.datum_of(group) == "NAP"
    assert mapper.points_of(group, LEVEL)[-1][1] == 3916.0

    taw = mapper.pick_group(groups, LEVEL, datum="TAW", now=NOW)

    assert mapper.points_of(taw, LEVEL)[-1][1] == 4149.0


def test_a_pinned_datum_never_falls_back_to_another() -> None:
    nap = _group([(NOW, 100.0)], datum="NAP")

    assert mapper.pick_group([nap], LEVEL, datum="TAW", now=NOW) is None


def test_among_the_same_datum_the_newest_value_wins() -> None:
    first = _group([(NOW - timedelta(hours=3), 1.0)])
    second = _group([(NOW - timedelta(minutes=10), 2.0)])

    assert mapper.pick_group([first, second], LEVEL, now=NOW) is second


def test_a_location_with_nothing_usable_has_no_group() -> None:
    assert mapper.pick_group([_group([(NOW, 99999.0)])], LEVEL, now=NOW) is None
    assert mapper.pick_group([], LEVEL, now=NOW) is None


def test_delivers_now_needs_a_value_of_the_last_day() -> None:
    stale = _group([(NOW - timedelta(days=2), 5.0)])
    fresh = _group([(NOW - timedelta(hours=23), 5.0)])

    assert mapper.delivers_now([stale], LEVEL, now=NOW) is None
    assert mapper.delivers_now([fresh], LEVEL, now=NOW) is fresh


def test_a_harbour_that_stopped_does_not_deliver() -> None:
    groups = fixtures.latest(fixtures.LOBITH_HARBOUR)["WaarnemingenLijst"]

    assert mapper.delivers_now(groups, LEVEL, now=NOW) is None
    assert mapper.pick_group(groups, LEVEL, now=NOW) is not None  # a value, but old


def test_the_catalog_gives_the_locations_per_quantity() -> None:
    found = mapper.locations_by_type(fixtures.catalog())

    assert fixtures.LOBITH in found[LEVEL] and fixtures.LOBITH in found[DISCHARGE]
    assert fixtures.YERSEKE in found[LEVEL] and fixtures.YERSEKE not in found[DISCHARGE]
    assert fixtures.HELMOND in found[DISCHARGE] and fixtures.HELMOND not in found[LEVEL]


def test_a_discharge_per_day_is_not_offered() -> None:
    catalog = {
        "LocatieLijst": [{"Locatie_MessageID": 1, "Code": "per.day"}],
        "AquoMetadataLijst": [
            {
                "AquoMetadata_MessageID": 7,
                "Compartiment": {"Code": "OW"},
                "Grootheid": {"Code": "Q"},
                "Eenheid": {"Code": "m3/d"},
            },
            {
                "AquoMetadata_MessageID": 8,
                "Compartiment": {"Code": "GW"},
                "Grootheid": {"Code": "WATHTE"},
                "Eenheid": {"Code": "cm"},
            },
        ],
        "AquoMetadataLocatieLijst": [
            {"Locatie_MessageID": 1, "AquoMetaData_MessageID": 7},
            {"Locatie_MessageID": 1, "AquoMetaData_MessageID": 8},
        ],
    }

    assert mapper.locations_by_type(catalog) == {LEVEL: {}, DISCHARGE: {}}


def test_a_station_from_a_location() -> None:
    location = mapper.locations_by_type(fixtures.catalog())[LEVEL][fixtures.LOBITH]

    station = mapper.station_from_rws(location, (LEVEL, DISCHARGE), datum="NAP", distance_km=12.3)

    assert station.provider == "rws"
    assert station.station_id == fixtures.LOBITH
    assert station.name == "Lobith, Bovenrijn, Tolkamer"
    assert station.measurement_types == (LEVEL, DISCHARGE)
    assert station.country_code == "NL"
    assert station.elevation_system == "NAP"
    assert station.institution == "Rijkswaterstaat"
    assert station.license_name == "Public domain"
    assert station.distance_km == 12.3
    assert 51 < station.latitude < 52 and 6 < station.longitude < 7


def test_a_location_without_a_name_uses_its_code() -> None:
    assert mapper.station_from_rws({"Code": "abc"}, (LEVEL,)).name == "abc"


@pytest.mark.parametrize(
    ("code", "kind", "measurement_type", "tidal"),
    [
        (fixtures.YERSEKE, "water_level", LEVEL, True),
        (fixtures.EEMDIJK, "discharge", DISCHARGE, True),
        (fixtures.LOBITH, "water_level", LEVEL, False),
        (fixtures.LOBITH, "discharge", DISCHARGE, False),
        (fixtures.LOCK, "water_level", LEVEL, False),
    ],
)
def test_tide_is_told_on_real_series(code, kind, measurement_type, tidal) -> None:
    group = mapper.pick_group(_groups(code, kind), measurement_type, now=NOW)

    points = mapper.points_of(group, measurement_type)

    assert mapper.is_tidal(points, measurement_type) is tidal


def test_a_short_or_empty_series_is_not_tidal() -> None:
    assert mapper.is_tidal([], LEVEL) is False
    start = NOW - timedelta(hours=5)
    short = [(start + timedelta(minutes=10 * i), 300.0 * (i % 2)) for i in range(30)]

    assert mapper.is_tidal(short, LEVEL) is False  # swings, but only five hours


def test_noise_is_not_a_tide() -> None:
    start = NOW - timedelta(hours=24)
    noisy = [(start + timedelta(minutes=10 * i), 500.0 + (i % 2)) for i in range(145)]

    assert mapper.is_tidal(noisy, LEVEL) is False


def test_one_flood_wave_is_not_a_tide() -> None:
    start = NOW - timedelta(hours=24)
    wave = [
        (start + timedelta(minutes=10 * i), 500.0 + 200 * (1 - abs(72 - i) / 72))
        for i in range(145)
    ]

    assert mapper.is_tidal(wave, LEVEL) is False


def test_the_observation_of_a_river_has_its_trends() -> None:
    group = mapper.pick_group(_groups(fixtures.LOBITH, "water_level"), LEVEL, now=NOW)

    observation = mapper.observation_from_rws(LEVEL, mapper.points_of(group, LEVEL))

    assert observation.value == 796.0
    assert observation.unit == "cm"
    assert observation.change_1h is not None
    assert observation.change_1d is not None
    assert observation.quality_flag is None
    assert observation.observed_on == mapper.points_of(group, LEVEL)[-1][0]


def test_the_observation_of_a_tidal_gauge_has_no_trends_but_its_extremes() -> None:
    group = mapper.pick_group(_groups(fixtures.YERSEKE, "water_level"), LEVEL, now=NOW)
    points = mapper.points_of(group, LEVEL)

    observation = mapper.observation_from_rws(LEVEL, points)

    assert observation.value == points[-1][1]
    assert observation.quality_flag == "tidal"
    assert observation.change_1h is None
    assert observation.change_1d is None
    assert observation.change_7d is None
    assert observation.minimum_30d == min(v for _, v in points)
    assert observation.maximum_30d == max(v for _, v in points)


def test_a_discharge_is_shown_in_cubic_metres_per_second() -> None:
    group = mapper.pick_group(_groups(fixtures.LOBITH, "discharge"), DISCHARGE, now=NOW)

    observation = mapper.observation_from_rws(DISCHARGE, mapper.points_of(group, DISCHARGE))

    assert observation.unit == "m³/s"
    # Two live groups (two methods): the one with the newest point is used.
    assert observation.value == 1355.0
