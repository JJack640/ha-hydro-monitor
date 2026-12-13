"""Tests for the eHYD contract check (the pure checks, on real captures)."""

import copy

import pytest

from tools import ehyd_contract_check as check

from tests import ehyd_fixtures as fixtures

NOW = fixtures.CAPTURED_AT


def test_the_real_captures_pass() -> None:
    assert check.check_surface(fixtures.surface(), now=NOW) == []
    assert check.check_groundwater(fixtures.groundwater(), now=NOW) == []
    assert (
        check.check_filter(
            "f", fixtures.answer("station_surface")["features"], check.REFERENCE_SURFACE
        )
        == []
    )
    assert (
        check.check_filter(
            "f",
            fixtures.answer("station_groundwater")["features"],
            check.REFERENCE_GROUNDWATER,
        )
        == []
    )


# --- gauges ------------------------------------------------------------------------


def _surface() -> list[dict]:
    return copy.deepcopy(fixtures.surface())


def test_too_few_gauges() -> None:
    assert check.check_surface(_surface()[:50], now=NOW) != []
    assert check.check_surface(None, now=NOW) != []


def test_a_renamed_or_missing_field_is_reported() -> None:
    rows = _surface()
    del rows[0]["properties"]["einheit"]

    assert any("missing key" in p and "einheit" in p for p in check.check_surface(rows, now=NOW))


def test_a_new_parameter_or_unit_is_reported() -> None:
    rows = _surface()
    rows[0]["properties"]["parameter"] = "T"
    rows[1]["properties"]["einheit"] = "l/s"

    problems = check.check_surface(rows, now=NOW)

    assert any("unexpected parameter" in p for p in problems)
    assert any("unexpected unit" in p for p in problems)


def test_a_unit_change_is_noticed_by_the_magnitude() -> None:
    """Test discharge in l/s (or cm in m) lands outside the plausible range."""
    rows = _surface()
    discharge = next(r for r in rows if r["properties"]["einheit"] == "m³/s")
    discharge["properties"]["wert"] = 5_000_000.0

    assert any("did the unit change" in p for p in check.check_surface(rows, now=NOW))


def test_bad_values_and_positions() -> None:
    rows = _surface()
    rows[0]["properties"]["wert"] = "x"
    rows[1]["geometry"] = {"type": "Point", "coordinates": [0.0, 0.0]}
    rows[2]["geometry"] = None
    rows[3]["geometry"] = {"coordinates": ["a", "b"]}

    problems = check.check_surface(rows, now=NOW)

    assert any("non-numeric value" in p for p in problems)
    assert any("outside Austria" in p for p in problems)
    assert any("no position" in p for p in problems)
    assert any("non-numeric position" in p for p in problems)


def test_the_station_number_must_stay_an_integer() -> None:
    rows = _surface()
    rows[0]["properties"]["hzbnr"] = "200014"

    assert any("hzbnr is not an integer" in p for p in check.check_surface(rows, now=NOW))


def test_a_timestamp_without_a_time_is_reported() -> None:
    rows = _surface()
    next(r for r in rows if r["properties"]["wert"] is not None)["properties"][
        "zeitpunkt"
    ] = "2026-12-10"

    assert any("unreadable timestamp" in p for p in check.check_surface(rows, now=NOW))


def test_a_stalled_service_is_reported() -> None:
    later = fixtures.CAPTURED_AT.replace(day=20)  # ten days on: every value is old

    assert any("stalled" in p for p in check.check_surface(_surface(), now=later))


def test_a_row_without_properties_is_reported() -> None:
    rows = _surface()
    rows[0] = {"properties": None}
    rows[1] = "x"

    assert any("no properties" in p for p in check.check_surface(rows, now=NOW))


# --- groundwater -----------------------------------------------------------------------


def _groundwater() -> list[dict]:
    return copy.deepcopy(fixtures.groundwater())


def test_too_few_groundwater_stations() -> None:
    assert check.check_groundwater(_groundwater()[:20], now=NOW) != []


def test_groundwater_problems() -> None:
    rows = _groundwater()
    del rows[0]["properties"]["bundesland"]
    rows[1]["properties"]["transp"] = "no"
    rows[2]["properties"]["wert"] = 171160.0  # millimetres?
    rows[3]["properties"]["wert"] = "x"
    rows[4]["properties"]["zeitpunkt"] = "yesterday"

    problems = check.check_groundwater(rows, now=NOW)

    assert any("missing key" in p for p in problems)
    assert any("not a flag" in p for p in problems)
    assert any("did the unit change" in p for p in problems)
    assert any("non-numeric value" in p for p in problems)
    assert any("unreadable date" in p for p in problems)


def test_a_stalled_groundwater_service_is_reported() -> None:
    later = fixtures.CAPTURED_AT.replace(day=28)

    assert any("stalled" in p for p in check.check_groundwater(_groundwater(), now=later))


# --- the filter ----------------------------------------------------------------------------


def test_the_filter_must_return_exactly_the_station() -> None:
    rows = fixtures.answer("station_surface")["features"]

    assert check.check_filter("f", [], "200014") != []
    assert check.check_filter("f", rows * 2, "200014") != []
    assert check.check_filter("f", None, "200014") != []
    assert any("not 999" in p for p in check.check_filter("f", rows, "999"))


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


@pytest.mark.asyncio
async def test_the_live_check_collects_failures_instead_of_raising(monkeypatch) -> None:
    """Test an unreachable service is a reported problem, not a traceback."""
    from custom_components.hydro_monitor.providers.ehyd.api import EhydConnectionError

    class _Client:
        def __init__(self, _session) -> None:
            pass

        async def async_get_stations(self, _collection):
            raise EhydConnectionError("down")

        async def async_get_filtered(self, _collection, _hzbnr):
            raise EhydConnectionError("down")

        async def async_get_diagram(self, _kind, _hzbnr):
            raise EhydConnectionError("down")

    monkeypatch.setattr(check, "EhydClient", _Client)

    problems = await check._check_live()

    # Two collections, two filters, three diagrams.
    assert len(problems) == 7 and all("request failed" in p for p in problems)


# --- the diagram endpoints ------------------------------------------------------------


def test_the_real_diagram_captures_pass() -> None:
    now = fixtures.DIAGRAM_CAPTURED_AT

    assert check.check_surface_diagram(fixtures.diagram("diagram_pegel_q"), now=now) == []
    assert (
        check.check_groundwater_diagram(fixtures.diagram("diagram_groundwater_30d"), now=now)
        == []
    )
    assert check.check_longterm(fixtures.diagram("diagram_longterm_long")) == []


def test_no_answer_for_the_reference_station_is_reported() -> None:
    assert check.check_surface_diagram(None) != []
    assert check.check_groundwater_diagram({"points_in_time": None, "values": None}) != []
    assert check.check_longterm(None) != []


def test_a_gauge_diagram_that_changed_is_reported() -> None:
    now = fixtures.DIAGRAM_CAPTURED_AT
    data = copy.deepcopy(fixtures.diagram("diagram_pegel_q"))
    data["einheit"] = "l/s"
    data["niedrigwasser"] = "n/a"
    data["hochwasser3"] = "9999"

    problems = check.check_surface_diagram(data, now=now)

    assert any("unit" in p for p in problems)
    assert any("niedrigwasser" in p for p in problems)
    assert any("no mark" in p for p in problems)


def test_a_stalled_or_renamed_gauge_diagram_is_reported() -> None:
    data = copy.deepcopy(fixtures.diagram("diagram_pegel_q"))
    later = fixtures.DIAGRAM_CAPTURED_AT.replace(day=20)

    assert any("newest point" in p for p in check.check_surface_diagram(data, now=later))

    del data["categories"]
    assert any("missing key" in p for p in check.check_surface_diagram(data))


def test_a_groundwater_diagram_that_changed_is_reported() -> None:
    data = copy.deepcopy(fixtures.diagram("diagram_groundwater_30d"))
    data["values"] = [str(float(v) * 100) if v else v for v in data["values"]]

    assert any(
        "plausible" in p
        for p in check.check_groundwater_diagram(data, now=fixtures.DIAGRAM_CAPTURED_AT)
    )
    assert check.check_groundwater_diagram(
        {"points_in_time": ["2026-12-01"], "values": ["500"]}
    ) != []


def test_statistics_that_changed_are_reported() -> None:
    data = copy.deepcopy(fixtures.diagram("diagram_longterm_long"))
    data["p5_data"][10] = data["max_data"][10] + 1
    assert any("not in order" in p for p in check.check_longterm(data))

    data = copy.deepcopy(fixtures.diagram("diagram_longterm_long"))
    data["mit_data"][3] = None
    assert any("gaps" in p for p in check.check_longterm(data))

    data = copy.deepcopy(fixtures.diagram("diagram_longterm_long"))
    data["points_in_time_historisch"] = data["points_in_time_historisch"][:300]
    assert any("365 calendar days" in p for p in check.check_longterm(data))

    del data["p95_data"]
    assert any("missing key" in p for p in check.check_longterm(data))
