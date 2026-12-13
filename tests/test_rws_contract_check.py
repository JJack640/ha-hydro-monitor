"""Tests for the Rijkswaterstaat contract check (the pure checks, on real captures)."""

import copy
from unittest.mock import AsyncMock

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.rws.api import RwsConnectionError, RwsResponseError
from tools import rws_contract_check as check

from tests import rws_fixtures as fixtures

LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
NOW = fixtures.CAPTURED_AT


def test_the_real_captures_pass() -> None:
    lobith = fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"]
    yerseke = fixtures.latest(fixtures.YERSEKE)["WaarnemingenLijst"]

    assert check.check_latest_shape(lobith, "x") == []
    assert check.check_reference(lobith, LEVEL, "l", now=NOW) == []
    assert check.check_reference(lobith, DISCHARGE, "q", now=NOW) == []
    assert check.check_reference(yerseke, LEVEL, "y", now=NOW) == []
    assert check.check_series(fixtures.series(fixtures.LOBITH, "water_level")["WaarnemingenLijst"], now=NOW) == []


def test_a_catalogue_that_changed_is_reported() -> None:
    assert check.check_catalog(None) != []
    assert check.check_catalog({"LocatieLijst": []}) != []

    # The trimmed capture has only seven locations: far below the minimum.
    problems = check.check_catalog(fixtures.catalog())

    assert any("water_level locations" in p for p in problems)
    assert any("discharge locations" in p for p in problems)


def test_locations_without_a_code_or_name_are_reported() -> None:
    catalog = copy.deepcopy(fixtures.catalog())
    catalog["LocatieLijst"][0]["Code"] = ""
    del catalog["LocatieLijst"][1]["Naam"]

    problems = check.check_catalog(catalog)

    assert "catalogue: a location without a code" in problems
    assert "catalogue: a location has no name or message id" in problems


def test_swapped_positions_are_reported(monkeypatch) -> None:
    monkeypatch.setattr(check, "MINIMUM_LOCATIONS", {LEVEL: 1, DISCHARGE: 1})
    catalog = copy.deepcopy(fixtures.catalog())

    assert check.check_catalog(catalog) == []

    for location in catalog["LocatieLijst"]:
        location["Lat"], location["Lon"] = location["Lon"], location["Lat"]

    assert any("outside the Netherlands" in p for p in check.check_catalog(catalog))


def test_a_changed_group_shape_is_reported() -> None:
    groups = copy.deepcopy(fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"])
    del groups[0]["MetingenLijst"]
    groups[1]["MetingenLijst"] = [{"Tijdstip": 1}]

    problems = check.check_latest_shape(groups, "x")

    assert any("lacks" in p for p in problems)
    assert any("Meetwaarde" in p for p in problems)
    assert check.check_latest_shape([], "x") != []
    assert check.check_latest_shape(None, "x") != []


def test_a_wrong_unit_datum_or_stale_value_is_reported() -> None:
    groups = copy.deepcopy(fixtures.latest(fixtures.LOBITH)["WaarnemingenLijst"])
    live = next(g for g in groups if g["AquoMetadata"]["Grootheid"]["Code"] == "WATHTE" and g["MetingenLijst"][0]["Tijdstip"].startswith("2026-12-13"))
    live["AquoMetadata"]["Eenheid"]["Code"] = "m"
    live["AquoMetadata"]["Hoedanigheid"]["Code"] = "XYZ"

    problems = check.check_reference(groups, LEVEL, "l", now=NOW)

    assert any("unit 'm'" in p for p in problems)
    assert any("datum 'XYZ'" in p for p in problems)

    later = NOW.replace(day=14)

    assert any("newest value" in p for p in check.check_reference(groups, LEVEL, "l", now=later))


def test_no_usable_group_is_reported() -> None:
    assert check.check_reference([], LEVEL, "l", now=NOW) != []


def test_a_stalled_service_is_reported() -> None:
    groups = fixtures.latest_all()["WaarnemingenLijst"]

    assert any("only" in p for p in check.check_delivering(LEVEL, groups, now=NOW))
    assert check.check_delivering(LEVEL, groups, now=NOW.replace(year=2024)) != []


def test_a_series_that_changed_is_reported() -> None:
    groups = copy.deepcopy(fixtures.series(fixtures.LOBITH, "water_level")["WaarnemingenLijst"])

    assert check.check_series(None, now=NOW) != []
    assert check.check_series([], now=NOW) != []

    for group in groups:
        group["MetingenLijst"] = group["MetingenLijst"][::3]  # half-hourly: 144 readings, but not at 10 minutes

    assert any("step is" in p for p in check.check_series(groups, now=NOW))

    for group in groups:
        group["MetingenLijst"] = group["MetingenLijst"][:10]

    assert any("only" in p for p in check.check_series(groups, now=NOW))


def test_main_reports_problems_and_exit_codes(capsys, monkeypatch) -> None:
    monkeypatch.setattr(check, "_check_live", AsyncMock(return_value=[]))

    assert check.main() == 0
    assert "OK" in capsys.readouterr().out

    monkeypatch.setattr(check, "_check_live", AsyncMock(return_value=["a", "b"]))

    assert check.main() == 1
    output = capsys.readouterr().out
    assert "2 problem(s)" in output and "- a" in output


@pytest.mark.asyncio
async def test_the_live_check_collects_failures_instead_of_raising(monkeypatch) -> None:
    class _Client:
        def __init__(self, session) -> None:
            pass

        async def async_get_catalog(self):
            return fixtures.catalog()

        async def async_get_latest(self, codes, types):
            if codes == ["nonexistent.station"]:
                raise RwsResponseError("HTTP 400: Locatie 'nonexistent.station' niet gevonden")

            raise RwsConnectionError("down")

        async def async_get_series(self, *args):
            raise RwsConnectionError("down")

    monkeypatch.setattr(check, "RwsClient", _Client)

    problems = await check._check_live()

    assert any("latest water_level request failed" in p for p in problems)
    assert any("latest discharge request failed" in p for p in problems)
    assert any("lobith" in p and "request failed" in p for p in problems)
    assert any("series request failed" in p for p in problems)
    assert not any("unknown location" in p for p in problems)


@pytest.mark.asyncio
async def test_a_failing_catalogue_ends_the_live_check(monkeypatch) -> None:
    class _Client:
        def __init__(self, session) -> None:
            pass

        async def async_get_catalog(self):
            raise RwsConnectionError("down")

    monkeypatch.setattr(check, "RwsClient", _Client)

    assert await check._check_live() == ["catalogue request failed: down"]
