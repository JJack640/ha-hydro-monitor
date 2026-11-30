"""Tests for the Hub'Eau contract check (the pure checks, on real captures)."""

import copy

from tools import hubeau_contract_check as check

from tests import hubeau_fixtures as fixtures

KEHL = fixtures.KEHL


# --- the real captures pass ----------------------------------------------------


def test_real_captures_pass() -> None:
    """Test everything the provider was built on is accepted."""
    assert check.check_stations(fixtures.stations()) == []
    assert check.check_probe("H", fixtures.probe("H"), must_contain=KEHL) == []
    assert check.check_probe("Q", fixtures.probe("Q")) == []
    assert (
        check.check_observation(
            "H",
            fixtures.latest(KEHL, "H"),
            minimum=check._KEHL_LEVEL_MM[0],
            maximum=check._KEHL_LEVEL_MM[1],
        )
        == []
    )
    assert (
        check.check_observation(
            "Q",
            fixtures.latest(KEHL, "Q"),
            minimum=check._KEHL_DISCHARGE_LS[0],
            maximum=check._KEHL_DISCHARGE_LS[1],
        )
        == []
    )
    assert check.check_history("H", fixtures.history(KEHL, "H")) == []
    assert check.check_groundwater_stations(fixtures.piezo_stations()) == []
    assert (
        check.check_groundwater_series("S", fixtures.piezo_series(fixtures.SCHORBACH))
        == []
    )


# --- stations ----------------------------------------------------------------------


def test_stations_need_a_list_with_the_reference_gauge() -> None:
    assert check.check_stations({}) != []
    assert check.check_stations([]) != []
    without_kehl = [s for s in fixtures.stations() if s["code_station"] != KEHL]
    assert any("reference" in p for p in check.check_stations(without_kehl))


def test_stations_report_missing_keys_and_positions() -> None:
    stations = copy.deepcopy(fixtures.stations())
    del stations[0]["libelle_station"]
    stations[1]["latitude_station"] = None

    problems = check.check_stations(stations)

    assert any("missing key" in p and "libelle_station" in p for p in problems)
    assert any("numeric position" in p for p in problems)


def test_stations_report_an_entry_that_is_not_an_object() -> None:
    assert any(
        "not an object" in p for p in check.check_stations([*fixtures.stations(), 5])
    )


# --- probe ---------------------------------------------------------------------------


def test_probe_needs_active_stations() -> None:
    assert check.check_probe("H", set()) != []
    assert check.check_probe("H", None) != []
    assert any(
        "did not report" in p
        for p in check.check_probe("H", {"X"}, must_contain=KEHL)
    )


# --- observations ----------------------------------------------------------------------


def test_a_unit_change_is_noticed_by_the_magnitude() -> None:
    """Test water level in cm (instead of mm) or discharge in m³/s is caught."""
    level = {**fixtures.latest(KEHL, "H"), "resultat_obs": 211}
    discharge = {**fixtures.latest(KEHL, "Q"), "resultat_obs": 1200}

    assert any(
        "unit" in p
        for p in check.check_observation("H", level, minimum=500, maximum=9000)
    )
    assert any(
        "unit" in p
        for p in check.check_observation(
            "Q", discharge, minimum=100_000, maximum=6_000_000
        )
    )


def test_observation_problems() -> None:
    row = fixtures.latest(KEHL, "H")
    bounds = {"minimum": 500, "maximum": 9000}

    assert check.check_observation("H", None, **bounds) != []
    assert check.check_observation("H", {**row, "resultat_obs": "x"}, **bounds) != []
    assert check.check_observation("H", {**row, "resultat_obs": True}, **bounds) != []
    assert check.check_observation("H", {**row, "date_obs": "yesterday"}, **bounds) != []
    assert any(
        "offset" in p
        for p in check.check_observation(
            "H", {**row, "date_obs": "2026-11-23T10:00:00"}, **bounds
        )
    )


# --- history ---------------------------------------------------------------------------


def test_history_problems() -> None:
    rows = fixtures.history(KEHL, "H")

    assert check.check_history("H", rows[:10]) != []
    assert check.check_history("H", None) != []
    assert check.check_history("H", [*rows[:-1], {**rows[-1], "resultat_obs": None}]) != []
    assert check.check_history("H", [*rows[:-1], {**rows[-1], "date_obs": "x"}]) != []
    assert check.check_history("H", [*rows[:-1], 7]) != []


# --- groundwater -----------------------------------------------------------------------


def test_groundwater_stations_problems() -> None:
    stations = copy.deepcopy(fixtures.piezo_stations())

    assert check.check_groundwater_stations([]) != []

    del stations[0]["libelle_pe"]
    assert any("missing key" in p for p in check.check_groundwater_stations(stations))

    stations = copy.deepcopy(fixtures.piezo_stations())
    stations[0]["code_bss"] = "BSS000NOSLASH"
    assert any("slash" in p for p in check.check_groundwater_stations(stations))

    stations = copy.deepcopy(fixtures.piezo_stations())
    for station in stations:
        station["altitude_station"] = None
    assert any("altitude" in p for p in check.check_groundwater_stations(stations))


def test_groundwater_series_problems() -> None:
    rows = fixtures.piezo_series(fixtures.SCHORBACH)

    assert check.check_groundwater_series("S", rows[:5]) != []
    assert any(
        "unit" in p
        for p in check.check_groundwater_series(
            "S", [{**rows[0], "niveau_eau_ngf": 277162.0}, *rows[1:]]
        )
    )
    assert check.check_groundwater_series(
        "S", [{**rows[0], "niveau_eau_ngf": "x"}, *rows[1:]]
    ) != []
    assert check.check_groundwater_series(
        "S", [{**rows[0], "date_mesure": "x"}, *rows[1:]]
    ) != []
    assert check.check_groundwater_series("S", [*rows[:-1], 3]) != []


def test_main_reports_problems_and_exit_codes(capsys, monkeypatch) -> None:
    async def clean() -> list[str]:
        return []

    async def drift() -> list[str]:
        return ["something changed"]

    monkeypatch.setattr(check, "_check_live", clean)
    assert check.main() == 0
    assert "OK" in capsys.readouterr().out

    monkeypatch.setattr(check, "_check_live", drift)
    assert check.main() == 1
    assert "something changed" in capsys.readouterr().out


# --- the newest hours, the daily history, the Vigicrues fallback ----------------------------


def test_the_real_new_captures_pass() -> None:
    assert check.check_recent("H", fixtures.recent("H")) == []
    assert (
        check.check_daily_history(
            "HIXnJ",
            fixtures.obs_elab("HIXnJ"),
            minimum_days=1095,
            bounds=check._STRASBOURG_DAILY_LEVEL_MM,
        )
        == []
    )


def _vigicrues_rows(value_mm: float, count: int = 10) -> list[dict]:
    return [
        {
            "date_obs": f"2026-11-29T{20 - index // 6:02d}:{(5 - index % 6) * 10:02d}:00Z",
            "resultat_obs": value_mm,
            "libelle_qualification_obs": None,
        }
        for index in range(count)
    ]


def test_vigicrues_rows_pass_and_a_unit_change_is_noticed() -> None:
    assert check.check_vigicrues("V", _vigicrues_rows(1180.0)) == []
    # Centimetres instead of metres would arrive as 118 mm after our conversion.
    assert any("unit" in p for p in check.check_vigicrues("V", _vigicrues_rows(118.0)))
    assert check.check_vigicrues("V", _vigicrues_rows(1180.0, count=2)) != []
    assert check.check_vigicrues("V", None) != []


def test_recent_rows_problems() -> None:
    rows = fixtures.recent("H")

    assert check.check_recent("H", rows[:2]) != []
    assert check.check_recent("H", None) != []
    assert any("newest first" in p for p in check.check_recent("H", list(reversed(rows))))
    assert check.check_recent("H", [*rows[:-1], {**rows[-1], "resultat_obs": "x"}]) != []
    assert check.check_recent("H", [*rows[:-1], {**rows[-1], "date_obs": "x"}]) != []
    assert check.check_recent("H", [*rows[:-1], 3]) != []


def test_daily_history_problems() -> None:
    rows = fixtures.obs_elab("HIXnJ")
    bounds = check._STRASBOURG_DAILY_LEVEL_MM

    def run(data) -> list[str]:
        return check.check_daily_history("H", data, minimum_days=1095, bounds=bounds)

    assert run(rows[:100]) != []
    assert run(None) != []
    assert any("unit" in p for p in run([{**rows[0], "resultat_obs_elab": 150.0}, *rows[1:]]))
    assert run([{**rows[0], "resultat_obs_elab": "x"}, *rows[1:]]) != []
    assert run([{**rows[0], "date_obs_elab": "nope"}, *rows[1:]]) != []
    assert run([*rows[:-1], 5]) != []


def test_a_new_status_or_qualification_code_is_reported() -> None:
    """Test the station history would silently keep other values: say so."""
    rows = fixtures.obs_elab("HIXnJ")
    bounds = check._STRASBOURG_DAILY_LEVEL_MM

    problems = check.check_daily_history(
        "H",
        [{**rows[0], "code_statut": 20, "code_qualification": 99}, *rows[1:]],
        minimum_days=1095,
        bounds=bounds,
    )

    assert any("unknown status" in p for p in problems)
    assert any("unknown qualification" in p for p in problems)


def test_missing_status_fields_are_reported() -> None:
    rows = [
        {"date_obs_elab": r["date_obs_elab"], "resultat_obs_elab": r["resultat_obs_elab"]}
        for r in fixtures.obs_elab("HIXnJ")
    ]

    problems = check.check_daily_history(
        "H", rows, minimum_days=1095, bounds=check._STRASBOURG_DAILY_LEVEL_MM
    )

    assert any("code_statut" in p for p in problems)
