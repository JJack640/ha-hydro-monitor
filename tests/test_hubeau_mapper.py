"""Tests for the Hub'Eau mapper, mostly against real captures."""

from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.hubeau.mapper import (
    reference_from_hubeau,
    observation_from_hubeau,
    station_from_hubeau,
)
from tests import hubeau_fixtures as fixtures

WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE


def _raw(code: str) -> dict:
    return next(s for s in fixtures.stations() if s["code_station"] == code)


# --- stations ----------------------------------------------------------------


def test_station_from_the_real_list() -> None:
    """Test the Rhine at Kehl."""
    station = station_from_hubeau(_raw(fixtures.KEHL), (WATER_LEVEL, DISCHARGE), 3.2)

    assert station.provider == "hubeau"
    assert station.station_id == fixtures.KEHL
    assert station.name == "Le Rhin en Allemagne [Kehl-Kronenhof]"
    assert station.waterbody == "Le Rhin"
    assert station.measurement_types == (WATER_LEVEL, DISCHARGE)
    assert station.latitude == pytest.approx(48.58, abs=0.1)
    assert station.longitude == pytest.approx(7.8, abs=0.2)
    assert station.country_code == "FR"
    assert station.distance_km == 3.2
    assert station.license_name == "Licence Ouverte (Etalab)"
    assert station.source_url == (
        f"https://hydro.eaufrance.fr/stationhydro/{fixtures.KEHL}/fiche"
    )


def test_station_names_the_author_to_cite() -> None:
    """Test the Licence Ouverte attribution travels with every station.

    It is shown as the device manufacturer.
    """
    station = station_from_hubeau(_raw(fixtures.KEHL), (WATER_LEVEL,))

    assert "Hub'Eau" in station.institution
    assert "Vigicrues" in station.institution


def test_commune_is_readable() -> None:
    """Test a real station: "STRASBOURG" becomes "Strasbourg"."""
    station = station_from_hubeau(_raw("A061005051"), (WATER_LEVEL,))

    assert station.locality == "Strasbourg"


@pytest.mark.parametrize(
    ("commune", "expected"),
    [
        ("SAINT-LOUIS", "Saint-Louis"),
        ("L'ISLE-ADAM", "L'Isle-Adam"),
        ("WALTENHEIM-SUR-ZORN", "Waltenheim-sur-Zorn"),
        ("SOULTZ-LES-BAINS", "Soultz-les-Bains"),
        ("LA CHAPELLE-EN-VERCORS", "La Chapelle-en-Vercors"),
        ("LE HAVRE", "Le Havre"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_commune_forms(commune: str | None, expected: str | None) -> None:
    """Test hyphens and apostrophes in French commune names."""
    station = station_from_hubeau(
        {"code_station": "X", "libelle_commune": commune}, (WATER_LEVEL,)
    )

    assert station.locality == expected


def test_station_survives_a_bare_record() -> None:
    """Test a record with only a code maps, named after its code."""
    station = station_from_hubeau({"code_station": "X1"}, (DISCHARGE,))

    assert station.name == "X1"
    assert station.latitude is None
    assert station.waterbody is None
    assert station.locality is None


# --- observations ------------------------------------------------------------


def test_water_level_is_converted_from_millimetres_to_centimetres() -> None:
    """Test the real Rhine reading: mm in, cm out."""
    latest = fixtures.latest(fixtures.KEHL, "H")
    observation = observation_from_hubeau(
        WATER_LEVEL, fixtures.history(fixtures.KEHL, "H"), latest
    )

    assert observation.unit == "cm"
    assert observation.value == latest["resultat_obs"] / 10
    assert observation.observed_on == datetime.fromisoformat(latest["date_obs"])
    assert observation.observed_on.tzinfo is not None


def test_discharge_is_converted_from_litres_to_cubic_metres() -> None:
    """Test the real Rhine discharge: 1 160 000 l/s are 1160 m³/s."""
    latest = fixtures.latest(fixtures.KEHL, "Q")
    observation = observation_from_hubeau(
        DISCHARGE, fixtures.history(fixtures.KEHL, "Q"), latest
    )

    assert observation.unit == "m³/s"
    assert observation.value == latest["resultat_obs"] / 1000
    assert 100 < observation.value < 20000  # a river, not a brook in l/s


def test_the_newest_observation_is_newer_than_the_last_hourly_point() -> None:
    """Test the value is the latest reading, the history only feeds the maths.

    The hourly history ends up to an hour before the newest reading (here the
    capture happens to end on the same time, so its last point is left out).
    """
    latest = fixtures.latest(fixtures.HEULACH, "H")
    history = [
        row
        for row in fixtures.history(fixtures.HEULACH, "H")
        if row["date_obs"] != latest["date_obs"]
    ]
    assert max(row["date_obs"] for row in history) < latest["date_obs"]

    observation = observation_from_hubeau(WATER_LEVEL, history, latest)

    assert observation.value == latest["resultat_obs"] / 10
    assert observation.observed_on == datetime.fromisoformat(latest["date_obs"])
    assert observation.sample_count == len(history) + 1


def test_trends_and_extremes_come_from_the_history() -> None:
    """Test trends against an independent calculation on the real history."""
    history = fixtures.history(fixtures.HEULACH, "H")
    latest = fixtures.latest(fixtures.HEULACH, "H")
    observation = observation_from_hubeau(WATER_LEVEL, history, latest)

    points = {
        datetime.fromisoformat(r["date_obs"]): r["resultat_obs"] / 10
        for r in [*history, latest]
    }
    newest = max(points)
    day = timedelta(days=1)

    def mean(start: datetime, end: datetime) -> float:
        window = [v for t, v in points.items() if start < t <= end]
        return sum(window) / len(window)

    assert observation.change_1d == pytest.approx(
        mean(newest - day, newest) - mean(newest - 2 * day, newest - day)
    )
    assert observation.change_7d == pytest.approx(
        mean(newest - day, newest) - mean(newest - 8 * day, newest - 7 * day)
    )
    assert observation.minimum_30d == min(points.values())
    assert observation.maximum_30d == max(points.values())


def test_quality_text_becomes_the_quality_flag() -> None:
    """Test "Non qualifiée" and "Douteuse" (the real Q at Kehl) are kept."""
    water = observation_from_hubeau(
        WATER_LEVEL, [], fixtures.latest(fixtures.KEHL, "H")
    )
    discharge = observation_from_hubeau(
        DISCHARGE, [], fixtures.latest(fixtures.KEHL, "Q")
    )

    assert water.quality_flag == "Non qualifiée"
    assert discharge.quality_flag == "Douteuse"


def test_a_sparse_series_still_gives_a_value() -> None:
    """Test Q at Kehl has about 20 values in 27 days: value yes, trend maybe not."""
    history = fixtures.history(fixtures.KEHL, "Q")
    assert len(history) < 50

    observation = observation_from_hubeau(
        DISCHARGE, history, fixtures.latest(fixtures.KEHL, "Q")
    )

    assert observation.value is not None
    assert observation.sample_count == len({r["date_obs"] for r in history} | {
        fixtures.latest(fixtures.KEHL, "Q")["date_obs"]
    })


def test_history_alone_gives_the_last_hourly_value() -> None:
    """Test without a newest observation the last history point is the value."""
    history = [
        {"date_obs": "2026-11-22T10:00:00Z", "resultat_obs": 1000.0},
        {"date_obs": "2026-11-22T11:00:00Z", "resultat_obs": 1200.0},
    ]

    observation = observation_from_hubeau(WATER_LEVEL, history, None)

    assert observation.value == 120.0
    assert observation.quality_flag is None


def test_the_latest_reading_wins_over_the_same_hour_in_the_history() -> None:
    """Test one timestamp is counted once, with the newest value."""
    history = [{"date_obs": "2026-11-22T11:00:00Z", "resultat_obs": 1200.0}]
    latest = {
        "date_obs": "2026-11-22T11:00:00Z",
        "resultat_obs": 1300.0,
        "libelle_qualification_obs": "Bonne",
    }

    observation = observation_from_hubeau(WATER_LEVEL, history, latest)

    assert observation.value == 130.0
    assert observation.sample_count == 1
    assert observation.quality_flag == "Bonne"


@pytest.mark.parametrize("value", [None, "n/a", "", float("nan")])
def test_unusable_values_are_skipped(value: object) -> None:
    """Test null and text readings never become the value."""
    history = [
        {"date_obs": "2026-11-22T10:00:00Z", "resultat_obs": 1000.0},
        {"date_obs": "2026-11-22T11:00:00Z", "resultat_obs": value},
    ]

    observation = observation_from_hubeau(WATER_LEVEL, history, None)

    assert observation.value == 100.0
    assert observation.sample_count == 1


def test_unusable_timestamps_are_skipped() -> None:
    """Test rows without a readable time are ignored."""
    history = [
        {"resultat_obs": 1.0},
        {"date_obs": "yesterday", "resultat_obs": 2.0},
        {"date_obs": "2026-11-22T11:00:00Z", "resultat_obs": 1200.0},
    ]

    assert observation_from_hubeau(WATER_LEVEL, history, None).sample_count == 1


def test_a_station_without_data_gives_an_empty_observation() -> None:
    """Test nothing at all: no value, the unit kept."""
    observation = observation_from_hubeau(DISCHARGE, [], None)

    assert observation.value is None
    assert observation.unit == "m³/s"
    assert observation.observed_on is None
    assert observation.quality_flag is None


def test_negative_levels_are_real() -> None:
    """Test a level below the gauge zero is not dropped."""
    observation = observation_from_hubeau(
        WATER_LEVEL, [{"date_obs": "2026-11-22T11:00:00Z", "resultat_obs": -150.0}], None
    )

    assert observation.value == -15.0
    assert observation.observed_on == datetime(2026, 11, 22, 11, 0, tzinfo=UTC)


# --- 1-hour trend and recent rows ---------------------------------------------------


def _recent_rows(newest: str, step_minutes: int, count: int, start_mm: float, mm_per_hour: float):
    from datetime import datetime, timedelta

    end = datetime.fromisoformat(newest)
    return [
        {
            "date_obs": (end - timedelta(minutes=step_minutes * index)).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "resultat_obs": start_mm + mm_per_hour * (count - 1 - index) * step_minutes / 60,
            "libelle_qualification_obs": "Non qualifiée",
        }
        for index in range(count)
    ]


def test_recent_rows_give_the_value_the_quality_and_the_hourly_trend(monkeypatch) -> None:
    """Test newest first: the first row is the value; 1000 mm/h are 100 cm/h."""
    history = fixtures.history(fixtures.KEHL, "H")
    newest = max(row["date_obs"] for row in history)
    recent = _recent_rows(newest.replace("Z", "+00:00"), 10, 36, 2000.0, 1000.0)
    recent = [{**row, "date_obs": row["date_obs"]} for row in recent]
    # Newer than the last hourly point: shift by 30 minutes.
    from datetime import datetime, timedelta

    shifted = [
        {
            **row,
            "date_obs": (
                datetime.fromisoformat(row["date_obs"].replace("Z", "+00:00"))
                + timedelta(minutes=30)
            ).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        for row in recent
    ]

    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.series._now",
        lambda: datetime.fromisoformat(shifted[0]["date_obs"].replace("Z", "+00:00")),
    )

    observation = observation_from_hubeau(WATER_LEVEL, history, shifted)

    assert observation.value == shifted[0]["resultat_obs"] / 10
    assert observation.quality_flag == "Non qualifiée"
    assert observation.change_1h == pytest.approx(100.0, rel=1e-3)  # cm per hour


def test_a_single_latest_row_still_works() -> None:
    """Test the older call form (one row) is accepted."""
    history = fixtures.history(fixtures.KEHL, "H")

    observation = observation_from_hubeau(
        WATER_LEVEL, history, fixtures.latest(fixtures.KEHL, "H")
    )

    assert observation.value is not None


# --- the station's history (obs_elab) -------------------------------------------------

DISCHARGE = HydroMeasurementType.DISCHARGE


def test_the_rhine_at_strasbourg_has_a_water_level_history() -> None:
    """Test 13 years of daily maxima, the not validated and doubtful left out."""
    reference, error = reference_from_hubeau(
        fixtures.obs_elab("HIXnJ"), WATER_LEVEL, "HIXnJ"
    )

    assert error is None and reference is not None
    assert reference.quantity == "HIXnJ"
    assert reference.unit == "cm"  # converted from mm
    assert reference.days == 5016 and reference.excluded == 64
    assert reference.years == pytest.approx(13.7, abs=0.1)
    assert reference.start.year == 2013
    # Sanity of the unit: the Rhine at Strasbourg is between 0.9 m and 3.3 m.
    assert 90 < reference.minimum < reference.median < reference.maximum < 400
    assert reference.reliable_up_to == 99.5


def test_the_doubtful_discharge_leaves_no_history_and_says_why() -> None:
    """Test the discharge here is mostly "doubtful": too few usable days remain."""
    for quantity in ("QIXnJ", "QmnJ"):
        reference, error = reference_from_hubeau(
            fixtures.obs_elab(quantity), DISCHARGE, quantity
        )

        assert reference is None
        assert quantity in error and "not validated or doubtful" in error
        assert "1095 needed" in error


def test_only_validated_and_not_doubtful_values_count() -> None:
    def rows(count: int, **codes: int) -> list[dict]:
        return [
            {
                "date_obs_elab": (date(2000, 1, 1) + timedelta(days=i)).isoformat(),
                "resultat_obs_elab": 1000.0 + i,
                **codes,
            }
            for i in range(count)
        ]

    good = rows(1200, code_statut=16, code_qualification=20)
    pre_validated = rows(1200, code_statut=12, code_qualification=16)
    raw = rows(1200, code_statut=4, code_qualification=20)
    doubtful = rows(1200, code_statut=16, code_qualification=12)
    no_codes = rows(1200)

    assert reference_from_hubeau(good, WATER_LEVEL, "HIXnJ")[0] is not None
    assert reference_from_hubeau(pre_validated, WATER_LEVEL, "HIXnJ")[0] is not None
    assert reference_from_hubeau(no_codes, WATER_LEVEL, "HIXnJ")[0] is not None  # not every station fills them
    assert reference_from_hubeau(raw, WATER_LEVEL, "HIXnJ")[0] is None
    assert reference_from_hubeau(doubtful, WATER_LEVEL, "HIXnJ")[0] is None
    # Dropped values are counted.
    reference, _ = reference_from_hubeau([*good, *raw], WATER_LEVEL, "HIXnJ")
    assert reference.excluded == 1200 and reference.days == 1200


def test_discharge_is_converted_to_cubic_metres_per_second() -> None:
    rows = [
        {
            "date_obs_elab": (date(2000, 1, 1) + timedelta(days=i)).isoformat(),
            "resultat_obs_elab": 5000.0,  # l/s
            "code_statut": 16,
            "code_qualification": 20,
        }
        for i in range(1200)
    ]

    reference, _ = reference_from_hubeau(rows, DISCHARGE, "QIXnJ")

    assert reference.unit == "m³/s"
    assert reference.median == 5.0


def test_a_station_without_daily_values_says_so() -> None:
    reference, error = reference_from_hubeau([], WATER_LEVEL, "HIXnJ")

    assert reference is None
    assert "no daily values" in error and "HIXnJ" in error


def test_unusable_daily_rows_are_skipped() -> None:
    rows = [
        {"date_obs_elab": "2010-01-01", "resultat_obs_elab": None},
        {"date_obs_elab": "not a date", "resultat_obs_elab": 1.0, "code_statut": 16},
        {"date_obs_elab": None, "resultat_obs_elab": 1.0},
        {"date_obs_elab": "2010-01-02", "resultat_obs_elab": "x"},
    ]

    reference, error = reference_from_hubeau(rows, WATER_LEVEL, "HIXnJ")

    assert reference is None and "0 usable" in error


def test_the_current_reading_is_placed_in_the_history() -> None:
    """Test the Rhine at 1.18 m (late November 2026) ranks as very low water."""
    from custom_components.hydro_monitor.providers.reference import history_class, rank

    reference, _ = reference_from_hubeau(fixtures.obs_elab("HIXnJ"), WATER_LEVEL, "HIXnJ")

    assert rank(reference, 118.1) < 5
    assert history_class(rank(reference, 118.1)) == "very_low"
    assert history_class(rank(reference, reference.median)) == "normal"
    assert history_class(rank(reference, reference.maximum + 10)) == "extreme"
