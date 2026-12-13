"""Tests for the eHYD catalog (nearby and search), on the real captures."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.ehyd import mapper
from custom_components.hydro_monitor.providers.ehyd.api import EhydConnectionError
from custom_components.hydro_monitor.providers.ehyd.catalog import EhydCatalog, _normalise
from tests import ehyd_fixtures as fixtures

DISCHARGE = HydroMeasurementType.DISCHARGE
WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL
MUNICH = {"latitude": 48.167, "longitude": 11.41}  # the user's Home Assistant


@pytest.fixture(autouse=True)
def captured_clock(monkeypatch):
    monkeypatch.setattr(mapper, "_now", lambda: fixtures.CAPTURED_AT)


def _catalog() -> EhydCatalog:
    """A catalog around a fake client, without __init__."""
    catalog = EhydCatalog.__new__(EhydCatalog)
    catalog._client = MagicMock()
    catalog._client.async_get_stations = AsyncMock(
        side_effect=lambda collection: (
            fixtures.surface() if collection.endswith("pegel_aktuell") else fixtures.groundwater()
        )
    )
    catalog._rows = {}

    return catalog


@pytest.mark.asyncio
async def test_nearby_gauges_are_sorted_by_distance() -> None:
    result = await _catalog().async_nearby_stations(DISCHARGE, **MUNICH, limit=None)

    distances = [station.distance_km for station in result]
    assert distances == sorted(distances)
    assert 50 < distances[0] < 150  # the nearest Austrian gauge from Munich
    assert all(s.measurement_types == (DISCHARGE,) for s in result)
    assert all(s.country_code == "AT" for s in result)


@pytest.mark.asyncio
async def test_discharge_and_water_level_come_from_the_same_collection_but_apart() -> None:
    catalog = _catalog()

    discharge = await catalog.async_nearby_stations(DISCHARGE, **MUNICH, limit=None)
    levels = await catalog.async_nearby_stations(WATER_LEVEL, **MUNICH, limit=None)

    assert {s.station_id for s in discharge}.isdisjoint({s.station_id for s in levels})
    assert len(discharge) == 266  # 268 gauges with Q, minus the two without a value
    assert len(levels) == 32
    # One request for both: the collection is read once per catalog.
    catalog._client.async_get_stations.assert_awaited_once()


@pytest.mark.asyncio
async def test_only_stations_that_deliver_now_are_offered() -> None:
    catalog = _catalog()

    discharge = {s.station_id for s in await catalog.async_nearby_stations(DISCHARGE, **MUNICH)}
    groundwater = {s.station_id for s in await catalog.async_nearby_stations(GROUNDWATER, **MUNICH)}

    silent = {
        str(r["properties"]["hzbnr"])
        for r in fixtures.surface()
        if r["properties"]["wert"] is None
    }
    stale = {
        str(r["properties"]["hzbnr"])
        for r in fixtures.groundwater()
        if r["properties"]["transp"]
    }
    assert silent and not (silent & discharge)
    assert stale and not (stale & groundwater)
    assert len(groundwater) == 230


@pytest.mark.asyncio
async def test_the_limit_cuts_the_nearest() -> None:
    catalog = _catalog()

    everyone = await catalog.async_nearby_stations(DISCHARGE, **MUNICH, limit=None)
    nearest = await catalog.async_nearby_stations(DISCHARGE, **MUNICH, limit=3)

    assert [s.station_id for s in nearest] == [s.station_id for s in everyone[:3]]


@pytest.mark.asyncio
async def test_springs_are_not_served() -> None:
    catalog = _catalog()

    assert await catalog.async_nearby_stations(
        HydroMeasurementType.SPRING_DISCHARGE, **MUNICH, limit=10
    ) == []
    assert (
        await catalog.async_search_stations(
            HydroMeasurementType.SPRING_DISCHARGE, "inn", **MUNICH, limit=10
        )
        == []
    )
    catalog._client.async_get_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_by_river() -> None:
    result = await _catalog().async_search_stations(DISCHARGE, "inn", **MUNICH, limit=50)

    assert result
    assert any(s.waterbody == "Inn" for s in result)
    assert [s.distance_km for s in result] == sorted(s.distance_km for s in result)


@pytest.mark.asyncio
async def test_search_by_state_and_service() -> None:
    result = await _catalog().async_search_stations(
        DISCHARGE, "vorarlberg", **MUNICH, limit=100
    )

    assert result and all("Vorarlberg" in s.institution for s in result)


@pytest.mark.asyncio
async def test_search_ignores_case_and_accents() -> None:
    catalog = _catalog()

    lower = await catalog.async_search_stations(GROUNDWATER, "worgl", **MUNICH, limit=10)
    upper = await catalog.async_search_stations(GROUNDWATER, "WÖRGL", **MUNICH, limit=10)

    assert lower and [s.station_id for s in lower] == [s.station_id for s in upper]
    assert all("Wörgl" in s.name for s in lower)


@pytest.mark.asyncio
async def test_search_by_station_number_and_the_limit() -> None:
    catalog = _catalog()

    by_number = await catalog.async_search_stations(DISCHARGE, "200014", **MUNICH, limit=5)
    limited = await catalog.async_search_stations(DISCHARGE, "a", **MUNICH, limit=4)

    assert [s.name for s in by_number] == ["Bangs"]
    assert len(limited) == 4


@pytest.mark.asyncio
async def test_search_for_nothing_asks_nothing() -> None:
    catalog = _catalog()

    assert await catalog.async_search_stations(DISCHARGE, "   ", **MUNICH, limit=5) == []
    assert await catalog.async_search_stations(DISCHARGE, "zzzz", **MUNICH, limit=5) == []


@pytest.mark.parametrize(("text", "expected"), [("Wörgl", "worgl"), ("INN", "inn"), ("Ä-Ö", "a-o")])
def test_normalise(text: str, expected: str) -> None:
    assert _normalise(text) == expected


@pytest.mark.asyncio
async def test_a_hanging_service_ends_at_the_budget() -> None:
    async def hang(_collection: str) -> list:
        await asyncio.sleep(10)
        return []

    catalog = _catalog()
    catalog._client.async_get_stations = hang

    with (
        patch(
            "custom_components.hydro_monitor.providers.ehyd.catalog.CATALOG_BUDGET_SECONDS",
            0.01,
        ),
        pytest.raises(EhydConnectionError, match="did not answer"),
    ):
        await catalog.async_nearby_stations(DISCHARGE, **MUNICH, limit=5)


@pytest.mark.asyncio
async def test_rows_without_a_position_are_sorted_last() -> None:
    rows = [
        {"properties": {"hzbnr": 1, "messstelle": "A", "parameter": "Q", "wert": 1,
                        "zeitpunkt": "2026-12-10T20:00:00+01:00"}},
        fixtures.row(fixtures.surface(), fixtures.BANGS),
    ]
    catalog = _catalog()
    catalog._client.async_get_stations = AsyncMock(return_value=rows)

    result = await catalog.async_nearby_stations(DISCHARGE, **MUNICH, limit=None)

    assert [s.name for s in result] == ["Bangs", "A"]
