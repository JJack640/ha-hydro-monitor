"""Tests for the Hub'Eau catalog."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.hubeau.api import (
    HubeauConnectionError,
)
from custom_components.hydro_monitor.providers.hubeau.catalog import (
    HubeauCatalog,
    _StationCache,
)
from tests import hubeau_fixtures as fixtures

WATER_LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE
STRASBOURG = {"latitude": 48.58, "longitude": 7.75}


def _catalog(
    *,
    in_radius: list | None = None,
    active: set[str] | list[set[str]] | None = None,
    national: list | Exception | None = None,
    cached: dict | None = None,
) -> HubeauCatalog:
    """Build a catalog around a fake client and store, without __init__."""
    catalog = HubeauCatalog.__new__(HubeauCatalog)
    catalog._client = MagicMock()
    catalog._client.async_get_stations_in_radius = AsyncMock(
        return_value=in_radius if in_radius is not None else fixtures.stations()
    )
    if isinstance(active, list):
        catalog._client.async_get_active_stations = AsyncMock(side_effect=active)
    else:
        catalog._client.async_get_active_stations = AsyncMock(
            return_value=active if active is not None else fixtures.probe("H")
        )
    if isinstance(national, Exception):
        catalog._client.async_get_all_stations = AsyncMock(side_effect=national)
    else:
        catalog._client.async_get_all_stations = AsyncMock(
            return_value=national
            if national is not None
            else fixtures.national_sample()["data"]
        )
    store = MagicMock()
    store.async_load = AsyncMock(return_value=cached)
    store.async_save = AsyncMock()
    catalog._hydro_cache = _StationCache(store)
    catalog._groundwater_cache = _StationCache(MagicMock())
    return catalog


# --- nearby ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_nearby_offers_only_stations_that_deliver_data() -> None:
    """Test the 16 stations in service are cut to the 13 that reported H."""
    catalog = _catalog(active=fixtures.probe("H"))

    result = await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=None)

    in_service = {s["code_station"] for s in fixtures.stations()}
    assert len(in_service) == 16
    assert {s.station_id for s in result} == fixtures.probe("H") & in_service
    assert len(result) == 13


@pytest.mark.asyncio
async def test_nearby_is_sorted_by_distance_and_marks_the_type() -> None:
    """Test nearest first, with the distance set and the asked type."""
    catalog = _catalog()

    result = await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=None)

    distances = [station.distance_km for station in result]
    assert distances == sorted(distances)
    assert all(d is not None and d < 40 for d in distances)
    assert all(s.measurement_types == (WATER_LEVEL,) for s in result)
    assert all(s.provider == "hubeau" for s in result)


@pytest.mark.asyncio
async def test_nearby_respects_the_limit() -> None:
    """Test only the nearest few are returned."""
    catalog = _catalog()

    result = await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=3)

    assert len(result) == 3
    everyone = await _catalog().async_nearby_stations(
        WATER_LEVEL, **STRASBOURG, limit=None
    )
    assert [s.station_id for s in result] == [s.station_id for s in everyone[:3]]


@pytest.mark.asyncio
async def test_discharge_is_checked_against_discharge_data() -> None:
    """Test Q asks for Q: 9 of the 16 deliver it."""
    catalog = _catalog(active=fixtures.probe("Q"))

    result = await catalog.async_nearby_stations(DISCHARGE, **STRASBOURG, limit=None)

    assert len(result) == 9
    grandeur = catalog._client.async_get_active_stations.await_args.args[1]
    assert grandeur == "Q"


@pytest.mark.asyncio
async def test_far_from_france_nothing_else_is_asked() -> None:
    """Test the empty list request ends it: no check for data, no cost.

    This is the case for every user in Germany opening the setup dialog.
    """
    catalog = _catalog(in_radius=[])

    result = await catalog.async_nearby_stations(
        WATER_LEVEL, latitude=48.14, longitude=11.58, limit=25
    )

    assert result == []
    catalog._client.async_get_stations_in_radius.assert_awaited_once()
    catalog._client.async_get_active_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_the_radius_is_one_request_with_the_widest_radius() -> None:
    """Test a single list request covering 200 km (no growing radius)."""
    catalog = _catalog()

    await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=25)

    catalog._client.async_get_stations_in_radius.assert_awaited_once_with(
        48.58, 7.75, 200
    )


@pytest.mark.asyncio
async def test_candidates_are_checked_100_at_a_time_and_stop_at_the_limit() -> None:
    """Test a big area: check the nearest 100, then the next, until enough."""
    raw = [
        {
            "code_station": f"A{i:09d}",
            "libelle_station": f"Station {i}",
            "latitude_station": 48.58 + i * 0.001,
            "longitude_station": 7.75,
        }
        for i in range(250)
    ]
    # The first chunk has 3 active stations, the second 30.
    first = {f"A{i:09d}" for i in (0, 1, 2)}
    second = {f"A{i:09d}" for i in range(100, 130)}
    catalog = _catalog(in_radius=raw, active=[first, second, set()])

    result = await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=10)

    assert len(result) == 10
    assert catalog._client.async_get_active_stations.await_count == 2  # not 3
    sent = [c.args[0] for c in catalog._client.async_get_active_stations.await_args_list]
    assert [len(chunk) for chunk in sent] == [100, 100]


@pytest.mark.asyncio
async def test_without_a_limit_every_candidate_is_checked() -> None:
    """Test limit=None goes through all chunks."""
    raw = [
        {"code_station": f"A{i:09d}", "latitude_station": 48.0, "longitude_station": 7.0}
        for i in range(150)
    ]
    catalog = _catalog(in_radius=raw, active=[set(), set()])

    assert await catalog.async_nearby_stations(
        WATER_LEVEL, **STRASBOURG, limit=None
    ) == []
    assert catalog._client.async_get_active_stations.await_count == 2


@pytest.mark.asyncio
async def test_stations_without_coordinates_sort_last() -> None:
    """Test a record without a position does not break the ordering."""
    raw = [
        {"code_station": "NOPOS", "libelle_station": "No position"},
        {
            "code_station": "NEAR",
            "libelle_station": "Near",
            "latitude_station": 48.6,
            "longitude_station": 7.75,
        },
    ]
    catalog = _catalog(in_radius=raw, active={"NOPOS", "NEAR"})

    result = await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=None)

    assert [s.station_id for s in result] == ["NEAR", "NOPOS"]
    assert result[1].distance_km == float("inf")


@pytest.mark.asyncio
async def test_records_without_a_code_are_ignored() -> None:
    """Test a malformed record does not reach the check."""
    catalog = _catalog(in_radius=[{"libelle_station": "no code"}], active=set())

    assert await catalog.async_nearby_stations(
        WATER_LEVEL, **STRASBOURG, limit=None
    ) == []
    catalog._client.async_get_active_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_spring_discharge_is_not_offered() -> None:
    """Test a type Hub'Eau does not deliver asks for nothing."""
    catalog = _catalog()

    result = await catalog.async_nearby_stations(
        HydroMeasurementType.SPRING_DISCHARGE, **STRASBOURG, limit=25
    )

    assert result == []
    catalog._client.async_get_stations_in_radius.assert_not_awaited()


# --- search ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_matches_the_name_ignoring_case_and_accents() -> None:
    """Test "strasbourg" finds the stations named after the city."""
    catalog = _catalog(active=set(), national=None)
    sample = fixtures.national_sample()["data"]
    names = [s["libelle_station"] for s in sample if "strasbourg" in s["libelle_station"].lower()]
    assert names, "the capture contains Strasbourg stations"
    catalog._client.async_get_active_stations = AsyncMock(
        side_effect=lambda codes, grandeur: set(codes)
    )

    for query in ("strasbourg", "STRASBOURG", "  Strasbourg "):
        result = await catalog.async_search_stations(
            WATER_LEVEL, query, **STRASBOURG, limit=50
        )
        assert {s.name for s in result} == {n for n in names}


@pytest.mark.asyncio
async def test_search_ignores_accents() -> None:
    """Test "saone" finds "Saône" and vice versa."""
    national = [
        {"code_station": "A1", "libelle_station": "La Saône à Mâcon",
         "latitude_station": 46.3, "longitude_station": 4.8},
    ]
    catalog = _catalog(national=national)
    catalog._client.async_get_active_stations = AsyncMock(return_value={"A1"})

    for query in ("saone", "Saône", "macon"):
        result = await catalog.async_search_stations(
            WATER_LEVEL, query, **STRASBOURG, limit=10
        )
        assert [s.station_id for s in result] == ["A1"]


@pytest.mark.asyncio
async def test_search_also_matches_river_commune_and_code() -> None:
    """Test the label is more than the station name."""
    national = [
        {"code_station": "A1", "libelle_station": "Station A",
         "libelle_cours_eau": "La Moselle", "libelle_commune": "METZ",
         "latitude_station": 49.1, "longitude_station": 6.2},
        {"code_station": "B2", "libelle_station": "Station B",
         "libelle_cours_eau": "La Meuse", "libelle_commune": "VERDUN",
         "latitude_station": 49.2, "longitude_station": 5.4},
    ]
    catalog = _catalog(national=national)
    catalog._client.async_get_active_stations = AsyncMock(
        side_effect=lambda codes, grandeur: set(codes)
    )

    async def found(query: str) -> list[str]:
        result = await catalog.async_search_stations(
            WATER_LEVEL, query, **STRASBOURG, limit=10
        )
        return [s.station_id for s in result]

    assert await found("moselle") == ["A1"]
    assert await found("verdun") == ["B2"]
    assert await found("b2") == ["B2"]


@pytest.mark.asyncio
async def test_search_returns_only_stations_with_data_nearest_first() -> None:
    """Test matches are checked for data and sorted by distance."""
    national = [
        {"code_station": "FAR", "libelle_station": "Rhin far",
         "latitude_station": 43.0, "longitude_station": 2.0},
        {"code_station": "NEAR", "libelle_station": "Rhin near",
         "latitude_station": 48.6, "longitude_station": 7.8},
        {"code_station": "SILENT", "libelle_station": "Rhin silent",
         "latitude_station": 48.5, "longitude_station": 7.7},
    ]
    catalog = _catalog(national=national)
    catalog._client.async_get_active_stations = AsyncMock(return_value={"FAR", "NEAR"})

    result = await catalog.async_search_stations(
        WATER_LEVEL, "rhin", **STRASBOURG, limit=10
    )

    assert [s.station_id for s in result] == ["NEAR", "FAR"]
    checked = catalog._client.async_get_active_stations.await_args.args[0]
    assert checked == ["NEAR", "SILENT", "FAR"]  # nearest first


@pytest.mark.asyncio
async def test_search_respects_the_limit() -> None:
    """Test no more results than the dropdown can take."""
    national = [
        {"code_station": f"A{i}", "libelle_station": f"Rhin {i}",
         "latitude_station": 48.0 + i * 0.01, "longitude_station": 7.0}
        for i in range(30)
    ]
    catalog = _catalog(national=national)
    catalog._client.async_get_active_stations = AsyncMock(
        side_effect=lambda codes, grandeur: set(codes)
    )

    result = await catalog.async_search_stations(
        WATER_LEVEL, "rhin", **STRASBOURG, limit=5
    )

    assert len(result) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["", "   "])
async def test_an_empty_search_finds_nothing_and_asks_nothing(query: str) -> None:
    """Test a blank query does not trigger the 1.2 MB download."""
    catalog = _catalog()

    assert await catalog.async_search_stations(
        WATER_LEVEL, query, **STRASBOURG, limit=10
    ) == []
    catalog._client.async_get_all_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_without_matches_does_not_check_for_data() -> None:
    """Test no candidates, no data request."""
    catalog = _catalog()

    assert await catalog.async_search_stations(
        WATER_LEVEL, "zzzzzz", **STRASBOURG, limit=10
    ) == []
    catalog._client.async_get_active_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_for_a_type_hubeau_does_not_serve_asks_nothing() -> None:
    """Test no name search for spring discharge."""
    catalog = _catalog()

    assert await catalog.async_search_stations(
        HydroMeasurementType.SPRING_DISCHARGE, "rhin", **STRASBOURG, limit=10
    ) == []
    catalog._client.async_get_all_stations.assert_not_awaited()


# --- the national list cache ---------------------------------------------------


@pytest.mark.asyncio
async def test_national_list_is_downloaded_once_and_persisted() -> None:
    """Test a second search within a day does not download again."""
    catalog = _catalog()
    catalog._client.async_get_active_stations = AsyncMock(return_value=set())

    await catalog.async_search_stations(WATER_LEVEL, "rhin", **STRASBOURG, limit=5)
    await catalog.async_search_stations(WATER_LEVEL, "kehl", **STRASBOURG, limit=5)

    catalog._client.async_get_all_stations.assert_awaited_once()
    (saved,) = catalog._hydro_cache.store.async_save.await_args.args
    assert datetime.fromisoformat(saved["loaded_at"]).tzinfo is not None
    assert len(saved["stations"]) == len(fixtures.national_sample()["data"])


@pytest.mark.asyncio
async def test_fresh_stored_list_avoids_the_download() -> None:
    """Test a persisted list younger than a day is used as it is."""
    loaded_at = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
    catalog = _catalog(
        cached={"loaded_at": loaded_at, "stations": fixtures.national_sample()["data"]}
    )
    catalog._client.async_get_active_stations = AsyncMock(return_value=set())

    await catalog.async_search_stations(WATER_LEVEL, "rhin", **STRASBOURG, limit=5)

    catalog._client.async_get_all_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_old_stored_list_is_refreshed() -> None:
    """Test a list older than a day is downloaded again."""
    loaded_at = (datetime.now(UTC) - timedelta(hours=30)).isoformat()
    catalog = _catalog(
        cached={"loaded_at": loaded_at, "stations": fixtures.national_sample()["data"]}
    )
    catalog._client.async_get_active_stations = AsyncMock(return_value=set())

    await catalog.async_search_stations(WATER_LEVEL, "rhin", **STRASBOURG, limit=5)

    catalog._client.async_get_all_stations.assert_awaited_once()


@pytest.mark.asyncio
async def test_stale_list_is_kept_when_the_refresh_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test an outage does not empty the search once a list is cached."""
    loaded_at = (datetime.now(UTC) - timedelta(hours=30)).isoformat()
    catalog = _catalog(
        national=HubeauConnectionError("down"),
        cached={"loaded_at": loaded_at, "stations": fixtures.national_sample()["data"]},
    )
    catalog._client.async_get_active_stations = AsyncMock(
        side_effect=lambda codes, grandeur: set(codes)
    )

    result = await catalog.async_search_stations(
        WATER_LEVEL, "strasbourg", **STRASBOURG, limit=5
    )

    assert result
    assert "using the cached one" in caplog.text
    catalog._hydro_cache.store.async_save.assert_not_awaited()


@pytest.mark.asyncio
async def test_failure_without_any_list_raises() -> None:
    """Test the first download failing is an error the config flow can report."""
    catalog = _catalog(national=HubeauConnectionError("down"))

    with pytest.raises(HubeauConnectionError):
        await catalog.async_search_stations(WATER_LEVEL, "rhin", **STRASBOURG, limit=5)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cached",
    [{"loaded_at": "garbage", "stations": []}, {"stations": "garbage"}, {}],
)
async def test_damaged_stored_data_leads_to_a_download(cached: dict) -> None:
    """Test a corrupt store is treated as empty."""
    catalog = _catalog(cached=cached)
    catalog._client.async_get_active_stations = AsyncMock(return_value=set())

    await catalog.async_search_stations(WATER_LEVEL, "rhin", **STRASBOURG, limit=5)

    catalog._client.async_get_all_stations.assert_awaited_once()


# --- time budget -----------------------------------------------------------------

BUDGET = "custom_components.hydro_monitor.providers.hubeau.catalog"


async def _hang(*args: object, **kwargs: object) -> object:
    await asyncio.sleep(60)


@pytest.mark.asyncio
async def test_a_hanging_request_ends_the_nearby_search() -> None:
    """Test a Hub'Eau hang is a provider failure, not a minute of waiting.

    The setup dialog waits for every provider, so without a budget a user in
    Germany would wait for a French service he has no use for.
    """
    catalog = _catalog()
    catalog._client.async_get_stations_in_radius = AsyncMock(side_effect=_hang)

    with patch(f"{BUDGET}.NEARBY_BUDGET_SECONDS", 0.05):
        with pytest.raises(HubeauConnectionError, match="did not answer"):
            await catalog.async_nearby_stations(
                WATER_LEVEL, latitude=48.14, longitude=11.58, limit=25
            )


@pytest.mark.asyncio
async def test_a_hang_while_checking_for_data_ends_the_nearby_search() -> None:
    """Test the budget covers the whole call, not only the list request."""
    catalog = _catalog()
    catalog._client.async_get_active_stations = AsyncMock(side_effect=_hang)

    with patch(f"{BUDGET}.NEARBY_BUDGET_SECONDS", 0.05):
        with pytest.raises(HubeauConnectionError):
            await catalog.async_nearby_stations(WATER_LEVEL, **STRASBOURG, limit=25)


@pytest.mark.asyncio
async def test_a_hanging_download_ends_the_search() -> None:
    """Test the search has its own, longer budget."""
    catalog = _catalog()
    catalog._client.async_get_all_stations = AsyncMock(side_effect=_hang)

    with patch(f"{BUDGET}.SEARCH_BUDGET_SECONDS", 0.05):
        with pytest.raises(HubeauConnectionError, match="did not answer"):
            await catalog.async_search_stations(
                WATER_LEVEL, "rhin", **STRASBOURG, limit=10
            )


def test_the_budgets_leave_room_for_the_clients_own_retry() -> None:
    """Test the budget is the short one: a hang ends before 30 s plus a retry."""
    from custom_components.hydro_monitor.providers.hubeau import const

    assert const.NEARBY_BUDGET_SECONDS < const.REQUEST_TIMEOUT_SECONDS * 2
    assert const.NEARBY_BUDGET_SECONDS < const.SEARCH_BUDGET_SECONDS
