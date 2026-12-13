"""Tests for the Rijkswaterstaat catalog (nearby and search), on the real captures."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.rws import mapper
from custom_components.hydro_monitor.providers.rws.api import RwsConnectionError
from custom_components.hydro_monitor.providers.rws.catalog import RwsCatalog, _normalise
from tests import rws_fixtures as fixtures

LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL


@pytest.fixture(autouse=True)
def captured_clock(monkeypatch):
    monkeypatch.setattr(mapper, "_now", lambda: fixtures.CAPTURED_AT)


def _catalog() -> RwsCatalog:
    """A catalog around a fake client, without __init__."""
    catalog = RwsCatalog.__new__(RwsCatalog)
    catalog._client = MagicMock()
    catalog._client.async_get_catalog = AsyncMock(return_value=fixtures.catalog())
    catalog._client.async_get_latest = AsyncMock(
        return_value=fixtures.latest_all()["WaarnemingenLijst"]
    )
    catalog._locations = None
    catalog._delivering = {}

    return catalog


@pytest.mark.asyncio
async def test_only_the_locations_delivering_now_are_offered() -> None:
    stations = await _catalog().async_nearby_stations(LEVEL, **fixtures.MUNICH)

    ids = {station.station_id for station in stations}

    assert fixtures.LOBITH in ids and fixtures.YERSEKE in ids and fixtures.LOCK in ids
    assert fixtures.LOBITH_HARBOUR not in ids  # last value a week old
    assert fixtures.SILENT not in ids  # nothing of the last day
    assert fixtures.HELMOND not in ids  # discharge only


@pytest.mark.asyncio
async def test_nearby_stations_are_sorted_by_distance_without_a_radius() -> None:
    stations = await _catalog().async_nearby_stations(LEVEL, **fixtures.MUNICH)

    distances = [station.distance_km for station in stations]

    assert distances == sorted(distances)
    assert 400 < distances[0] < 700  # Munich is far from the Netherlands
    assert all(station.measurement_types == (LEVEL,) for station in stations)
    assert all(station.country_code == "NL" for station in stations)


@pytest.mark.asyncio
async def test_the_limit_cuts_the_list() -> None:
    stations = await _catalog().async_nearby_stations(LEVEL, **fixtures.MUNICH, limit=2)

    assert len(stations) == 2


@pytest.mark.asyncio
async def test_a_level_carries_its_datum_a_discharge_has_none() -> None:
    catalog = _catalog()

    levels = {s.station_id: s for s in await catalog.async_nearby_stations(LEVEL, **fixtures.MUNICH)}
    discharges = await catalog.async_nearby_stations(DISCHARGE, **fixtures.MUNICH)

    assert levels[fixtures.MAASTRICHT].elevation_system == "NAP"
    assert fixtures.HELMOND in {s.station_id for s in discharges}
    assert all(s.elevation_system is None for s in discharges)


@pytest.mark.asyncio
async def test_each_quantity_is_looked_up_once_per_catalog() -> None:
    catalog = _catalog()

    await catalog.async_nearby_stations(LEVEL, **fixtures.MUNICH)
    await catalog.async_nearby_stations(LEVEL, **fixtures.MUNICH)
    await catalog.async_search_stations(LEVEL, "lobith", **fixtures.MUNICH, limit=5)
    await catalog.async_nearby_stations(DISCHARGE, **fixtures.MUNICH)

    catalog._client.async_get_catalog.assert_awaited_once()
    assert catalog._client.async_get_latest.await_count == 2


@pytest.mark.asyncio
async def test_a_type_the_service_does_not_have_is_empty() -> None:
    catalog = _catalog()

    assert await catalog.async_nearby_stations(GROUNDWATER, **fixtures.MUNICH) == []
    assert await catalog.async_search_stations(GROUNDWATER, "x", **fixtures.MUNICH, limit=5) == []
    catalog._client.async_get_catalog.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_finds_by_name_or_code_ignoring_case_and_accents() -> None:
    catalog = _catalog()

    by_name = await catalog.async_search_stations(LEVEL, "LOBITH", **fixtures.MUNICH, limit=5)
    by_code = await catalog.async_search_stations(LEVEL, "bovenrijn.tolkamer", **fixtures.MUNICH, limit=5)

    assert [s.station_id for s in by_name] == [fixtures.LOBITH]  # the harbour is silent
    assert [s.station_id for s in by_code] == [fixtures.LOBITH]


@pytest.mark.asyncio
async def test_search_respects_limit_and_blank_query() -> None:
    catalog = _catalog()

    assert len(await catalog.async_search_stations(LEVEL, "e", **fixtures.MUNICH, limit=1)) == 1
    assert await catalog.async_search_stations(LEVEL, "  ", **fixtures.MUNICH, limit=5) == []
    assert await catalog.async_search_stations(LEVEL, "zzzz", **fixtures.MUNICH, limit=5) == []


def test_accents_and_case_are_ignored() -> None:
    assert _normalise("Ĳmuiden Ménage") == _normalise("ĳmuiden menage")


@pytest.mark.asyncio
async def test_a_hanging_service_ends_at_the_budget() -> None:
    async def hang() -> dict:
        await asyncio.sleep(10)
        return {}

    catalog = _catalog()
    catalog._client.async_get_catalog = hang

    with (
        patch("custom_components.hydro_monitor.providers.rws.catalog.CATALOG_BUDGET_SECONDS", 0.01),
        pytest.raises(RwsConnectionError, match="did not answer"),
    ):
        await catalog.async_nearby_stations(LEVEL, **fixtures.MUNICH)
