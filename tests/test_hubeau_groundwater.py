"""Tests for the Hub'Eau groundwater (piezometry) support."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers.hubeau.api import (
    HubeauClient,
    HubeauConnectionError,
    HubeauResponseError,
)
from custom_components.hydro_monitor.providers.hubeau.catalog import (
    HubeauCatalog,
    _bbox,
    _StationCache,
)
from custom_components.hydro_monitor.providers.hubeau.fetcher import (
    HubeauGroundwaterFetcher,
)
from custom_components.hydro_monitor.providers.hubeau.mapper import (
    groundwater_observation_from_hubeau,
    groundwater_station_from_hubeau,
)
from custom_components.hydro_monitor.providers.hubeau.provider import HUBEAU_PROVIDER
from tests import hubeau_fixtures as fixtures
from tests.test_hubeau_api import _client, _data

GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL
PIEZO = "https://hubeau.eaufrance.fr/api/v1/niveaux_nappes"
STRASBOURG = {"latitude": 48.58, "longitude": 7.75}


def _raw_station(code: str) -> dict:
    return next(s for s in fixtures.piezo_stations() if s["code_bss"] == code)


def _active_positions() -> dict[str, tuple[float, float]]:
    positions: dict[str, tuple[float, float]] = {}
    for row in fixtures.piezo_active():
        positions.setdefault(row["code_bss"], (row["latitude"], row["longitude"]))
    return positions


# --- API ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_active_stations_come_from_the_real_time_series() -> None:
    """Test one series request tells which stations of an area deliver."""
    client, session = _client(fixtures.load("piezo_active.json"))

    active = await client.async_get_active_groundwater_stations(fixtures.PIEZO_BBOX)

    assert set(active) == {s["code_bss"] for s in fixtures.piezo_stations()}
    assert len(active) == 6
    latitude, longitude = active[fixtures.SCHORBACH]
    assert 49.0 < latitude < 49.2 and 7.3 < longitude < 7.5
    (call,) = session.calls
    assert call["url"] == f"{PIEZO}/chroniques_tr"
    assert call["params"]["bbox"] == "7.0,48.0,8.5,49.2"
    # Only the rows of the last day, only the three fields needed.
    since = datetime.strptime(
        call["params"]["date_debut_mesure"], "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=UTC)
    assert 23 <= (datetime.now(UTC) - since).total_seconds() / 3600 <= 25
    assert call["params"]["fields"] == "code_bss,latitude,longitude"


@pytest.mark.asyncio
async def test_active_stations_skip_rows_without_a_position() -> None:
    """Test a row missing its code or coordinates is ignored."""
    client, _session = _client(
        _data(
            [
                {"code_bss": "A/1", "latitude": 48.0, "longitude": 7.0},
                {"code_bss": "B/1", "latitude": None, "longitude": 7.0},
                {"latitude": 48.0, "longitude": 7.0},
                {"code_bss": "C/1", "latitude": "x", "longitude": 7.0},
            ]
        )
    )

    assert await client.async_get_active_groundwater_stations((7, 48, 8, 49)) == {
        "A/1": (48.0, 7.0)
    }


@pytest.mark.asyncio
async def test_station_details_are_loaded_by_code_with_few_fields() -> None:
    """Test the stations request names the codes and filters the fields."""
    client, session = _client(fixtures.load("piezo_stations.json"))
    codes = [fixtures.SCHORBACH, fixtures.VOYER]

    stations = await client.async_get_groundwater_stations(codes)

    assert len(stations) == 6  # the fixture holds the whole box
    (call,) = session.calls
    assert call["url"] == f"{PIEZO}/stations"
    assert call["params"]["code_bss"] == "01673X0009/F,02327X0032/F"
    assert call["params"]["size"] == 2
    assert "altitude_station" in call["params"]["fields"]
    assert call["params"]["fields"].count(",") < 12


@pytest.mark.asyncio
async def test_station_codes_are_requested_in_chunks() -> None:
    """Test a long list is split so the URL stays short."""
    codes = [f"{index:05d}X0001/F" for index in range(120)]
    client, session = _client(_data([]), _data([]))

    await client.async_get_groundwater_stations(codes)

    assert [len(call["params"]["code_bss"].split(",")) for call in session.calls] == [
        100,
        20,
    ]


@pytest.mark.asyncio
async def test_no_codes_asks_nothing() -> None:
    """Test an empty list makes no request."""
    client, session = _client()

    assert await client.async_get_groundwater_stations([]) == []
    assert session.calls == []


@pytest.mark.asyncio
async def test_one_station_and_an_unknown_one() -> None:
    """Test a station is loaded by code and an unknown one is an error."""
    client, session = _client(_data([_raw_station(fixtures.SCHORBACH)]))

    assert (await client.async_get_groundwater_station(fixtures.SCHORBACH))[
        "code_bss"
    ] == fixtures.SCHORBACH
    assert session.calls[0]["params"]["code_bss"] == fixtures.SCHORBACH

    client, _session = _client(_data([]))
    with pytest.raises(HubeauResponseError, match="not found"):
        await client.async_get_groundwater_station("00000X0000/X")


@pytest.mark.asyncio
async def test_series_request_asks_for_the_newest_rows() -> None:
    """Test the series is newest first, about 33 days, two fields."""
    client, session = _client(fixtures.load(f"piezo_series_{'01673X0009_F'}.json"))

    series = await client.async_get_groundwater_series(fixtures.SCHORBACH)

    assert len(series) == 800
    (call,) = session.calls
    assert call["url"] == f"{PIEZO}/chroniques_tr"
    assert call["params"] == {
        "code_bss": fixtures.SCHORBACH,
        "sort": "desc",
        "size": 800,
        "fields": "date_mesure,niveau_eau_ngf",
    }


# --- mapper ------------------------------------------------------------------


def test_station_from_the_real_list() -> None:
    """Test a real piezometry station becomes a groundwater station."""
    station = groundwater_station_from_hubeau(_raw_station(fixtures.SCHORBACH), 12.3)

    assert station.provider == "hubeau"
    assert station.station_id == fixtures.SCHORBACH
    assert station.name == "Grès du Trias inférieur (GTI) à SCHORBACH"
    assert station.measurement_types == (GROUNDWATER,)
    assert station.country_code == "FR"
    assert station.locality == "Schorbach"
    assert station.latitude == pytest.approx(49.079, abs=0.001)
    assert station.longitude == pytest.approx(7.406, abs=0.001)
    # The list writes the altitude as text.
    assert station.elevation_ground == pytest.approx(302.28)
    assert station.elevation_system == "NGF"
    assert station.hydrogeological_region_code == "CG105"
    assert station.hydrogeological_region.startswith("Grès du Trias")
    assert station.distance_km == 12.3


def test_station_names_the_author_to_cite() -> None:
    """Test the groundwater data are credited to ADES under the open licence."""
    station = groundwater_station_from_hubeau(_raw_station(fixtures.SCHORBACH))

    assert station.institution == "Hub'Eau · ADES (BRGM)"
    assert station.license_name == "Licence Ouverte (Etalab)"
    # The code contains a slash and stays readable in the link.
    assert station.source_url == (
        "https://ades.eaufrance.fr/Fiche/PtEau?Code=01673X0009/F"
    )


def test_station_survives_a_bare_record() -> None:
    """Test a record with only a code still maps."""
    station = groundwater_station_from_hubeau({"code_bss": "00001X0001/P"})

    assert station.name == "00001X0001/P"
    assert station.latitude is None and station.elevation_ground is None
    assert station.hydrogeological_region is None
    assert station.locality is None


def test_the_level_is_in_metres_above_sea_level() -> None:
    """Test value, unit and timestamp of the newest hourly level."""
    series = fixtures.piezo_series(fixtures.SCHORBACH)

    observation = groundwater_observation_from_hubeau(series, 302.28)

    assert observation.measurement_type is GROUNDWATER
    assert observation.value == series[0]["niveau_eau_ngf"]
    assert observation.unit == "m NGF"
    assert observation.observed_on == datetime.fromisoformat(series[0]["date_mesure"])
    assert observation.sample_count == 800


def test_depth_below_ground_is_ground_level_minus_water_level() -> None:
    """Test the depth uses the station altitude, not the measurement mark.

    At Voyer the top of the piezometer lies 1.9 m below the ground, so the
    API's own `profondeur_nappe` would be 1.9 m too small.
    """
    series = fixtures.piezo_series(fixtures.VOYER)
    ground = float(_raw_station(fixtures.VOYER)["altitude_station"])

    observation = groundwater_observation_from_hubeau(series, ground)

    assert observation.depth_below_ground is not None
    assert observation.depth_below_ground.unit == "m"
    assert observation.depth_below_ground.value == pytest.approx(
        ground - series[0]["niveau_eau_ngf"], abs=0.001
    )
    assert observation.depth_below_ground.value > 0


def test_without_a_ground_level_there_is_no_depth() -> None:
    """Test the depth is left out rather than guessed."""
    observation = groundwater_observation_from_hubeau(
        fixtures.piezo_series(fixtures.SCHORBACH), None
    )

    assert observation.value is not None
    assert observation.depth_below_ground is None


def test_trends_and_extremes_come_from_the_series() -> None:
    """Test the 24-hour-mean trends and the extremes of the real series."""
    series = fixtures.piezo_series(fixtures.SCHORBACH)
    levels = [row["niveau_eau_ngf"] for row in series]

    observation = groundwater_observation_from_hubeau(series, 302.28)

    assert observation.minimum_30d == min(levels)
    assert observation.maximum_30d == max(levels)
    assert observation.change_1d is not None
    assert observation.change_7d is not None


def test_unusable_rows_are_skipped_and_an_empty_series_is_empty() -> None:
    """Test bad rows do not break the mapping."""
    rows = [
        {"date_mesure": "2026-11-23T04:00:00Z", "niveau_eau_ngf": 277.0},
        {"date_mesure": "nonsense", "niveau_eau_ngf": 278.0},
        {"date_mesure": "2026-11-23T03:00:00Z", "niveau_eau_ngf": None},
        {"date_mesure": "2026-11-23T02:00:00Z", "niveau_eau_ngf": "x"},
    ]

    observation = groundwater_observation_from_hubeau(rows, 300.0)

    assert observation.value == 277.0
    assert observation.sample_count == 1
    assert observation.depth_below_ground.value == 23.0

    empty = groundwater_observation_from_hubeau([], 300.0)
    assert empty.value is None and empty.depth_below_ground is None


# --- catalog -----------------------------------------------------------------


def _catalog(
    *,
    active: dict[str, tuple[float, float]] | None = None,
    cached: dict | None = None,
) -> HubeauCatalog:
    """Build a catalog around a fake client, without __init__."""
    catalog = HubeauCatalog.__new__(HubeauCatalog)
    catalog._client = MagicMock()
    catalog._client.async_get_all_groundwater_stations = AsyncMock(
        return_value=list(fixtures.piezo_stations())
    )
    store = MagicMock()
    store.async_load = AsyncMock(return_value=cached)
    store.async_save = AsyncMock()
    catalog._hydro_cache = _StationCache(MagicMock())
    catalog._groundwater_cache = _StationCache(store)
    catalog._client.async_get_active_groundwater_stations = AsyncMock(
        return_value=_active_positions() if active is None else active
    )
    catalog._client.async_get_groundwater_stations = AsyncMock(
        side_effect=lambda codes: [
            s for s in fixtures.piezo_stations() if s["code_bss"] in codes
        ]
    )
    return catalog


def test_bounding_box_around_a_point() -> None:
    """Test the box is wider in longitude than in latitude."""
    min_lon, min_lat, max_lon, max_lat = _bbox(48.58, 7.75, 200)

    assert (min_lat + max_lat) / 2 == pytest.approx(48.58, abs=0.001)
    assert (min_lon + max_lon) / 2 == pytest.approx(7.75, abs=0.001)
    assert max_lat - min_lat == pytest.approx(2 * 200 / 111, abs=0.001)
    assert (max_lon - min_lon) > (max_lat - min_lat)


@pytest.mark.asyncio
async def test_nearby_groundwater_is_sorted_by_distance() -> None:
    """Test the real-time stations come nearest first with their distance."""
    catalog = _catalog()

    result = await catalog.async_nearby_stations(GROUNDWATER, **STRASBOURG, limit=None)

    assert len(result) == 6
    distances = [station.distance_km for station in result]
    assert distances == sorted(distances)
    assert result[0].station_id == "02713X0105/PZ1"
    assert 20 < distances[0] < 30
    assert all(s.measurement_types == (GROUNDWATER,) for s in result)
    catalog._client.async_get_active_groundwater_stations.assert_awaited_once()
    asked_box = catalog._client.async_get_active_groundwater_stations.await_args.args[0]
    assert asked_box == _bbox(48.58, 7.75, 200)


@pytest.mark.asyncio
async def test_nearby_groundwater_respects_the_limit_before_loading_details() -> None:
    """Test only the nearest stations are loaded."""
    catalog = _catalog()

    result = await catalog.async_nearby_stations(GROUNDWATER, **STRASBOURG, limit=2)

    assert [s.station_id for s in result] == ["02713X0105/PZ1", "02713X0132/PZ-8"]
    (codes,) = catalog._client.async_get_groundwater_stations.await_args.args
    assert len(codes) == 2


@pytest.mark.asyncio
async def test_nearby_groundwater_far_from_france_asks_nothing_more() -> None:
    """Test an empty area costs the one request."""
    catalog = _catalog(active={})

    result = await catalog.async_nearby_stations(
        GROUNDWATER, latitude=48.14, longitude=11.58, limit=25
    )

    assert result == []
    catalog._client.async_get_groundwater_stations.assert_awaited_once_with([])


@pytest.mark.asyncio
async def test_nearby_groundwater_drops_stations_outside_the_radius() -> None:
    """Test the corners of the box (farther than the radius) are cut off."""
    catalog = _catalog(
        active={
            "NEAR/1": (48.60, 7.80),
            "CORNER/1": (50.30, 10.40),  # inside the box, ~330 km away
        }
    )

    result = await catalog.async_nearby_stations(GROUNDWATER, **STRASBOURG, limit=None)

    assert catalog._client.async_get_groundwater_stations.await_args.args[0] == [
        "NEAR/1"
    ]
    assert result == []  # NEAR/1 has no details in the fixture


@pytest.mark.asyncio
async def test_nearby_groundwater_skips_a_station_without_details() -> None:
    """Test a station the details request does not return is left out."""
    positions = _active_positions()
    positions["GHOST/1"] = (48.58, 7.75)
    catalog = _catalog(active=positions)

    result = await catalog.async_nearby_stations(GROUNDWATER, **STRASBOURG, limit=None)

    assert "GHOST/1" not in {s.station_id for s in result}
    assert len(result) == 6


@pytest.mark.asyncio
async def test_nearby_groundwater_has_a_time_budget() -> None:
    """Test a hanging Hub'Eau becomes a connection error, not a frozen dialog."""

    async def hang(*_args: object) -> dict:
        import asyncio

        await asyncio.sleep(10)
        return {}

    catalog = _catalog()
    catalog._client.async_get_active_groundwater_stations = hang

    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.catalog."
            "NEARBY_BUDGET_SECONDS",
            0.01,
        ),
        pytest.raises(HubeauConnectionError, match="did not answer"),
    ):
        await catalog.async_nearby_stations(GROUNDWATER, **STRASBOURG, limit=5)


# --- name search -------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_matches_commune_name_code_and_aquifer() -> None:
    """Test a groundwater station is found by what a person knows about it."""
    catalog = _catalog()

    async def search(query: str) -> list[str]:
        return [
            station.station_id
            for station in await catalog.async_search_stations(
                GROUNDWATER, query, latitude=48.14, longitude=11.58, limit=10
            )
        ]

    assert await search("Schorbach") == [fixtures.SCHORBACH]
    assert await search("schorbach") == [fixtures.SCHORBACH]  # case
    # Accents and case are ignored, and the aquifer name counts.
    assert set(await search("GRES vosgien")) == {"02332X0198/F3", "01686X0100/F"}
    assert fixtures.VOYER in await search("voyer")
    assert await search("01673X0009") == [fixtures.SCHORBACH]  # code
    assert await search("nothing like this") == []
    assert await search("   ") == []


@pytest.mark.asyncio
async def test_search_sorts_by_distance_and_applies_the_limit() -> None:
    """Test the matches nearest to the home location come first."""
    catalog = _catalog()

    near_strasbourg = await catalog.async_search_stations(
        GROUNDWATER, "a", **STRASBOURG, limit=3
    )

    assert len(near_strasbourg) == 3
    distances = [station.distance_km for station in near_strasbourg]
    assert distances == sorted(distances)
    assert distances[0] < 40
    assert all(s.measurement_types == (GROUNDWATER,) for s in near_strasbourg)


@pytest.mark.asyncio
async def test_search_works_from_far_away() -> None:
    """Test a search from Munich finds Alsace stations with their distance."""
    catalog = _catalog()

    (station,) = await catalog.async_search_stations(
        GROUNDWATER, "Schorbach", latitude=48.14, longitude=11.58, limit=10
    )

    assert station.station_id == fixtures.SCHORBACH
    assert station.distance_km > 300


@pytest.mark.asyncio
async def test_search_downloads_the_list_once_and_stores_it() -> None:
    """Test the national list is kept for the next search."""
    catalog = _catalog()

    await catalog.async_search_stations(GROUNDWATER, "a", **STRASBOURG, limit=3)
    await catalog.async_search_stations(GROUNDWATER, "b", **STRASBOURG, limit=3)

    catalog._client.async_get_all_groundwater_stations.assert_awaited_once()
    (saved,) = catalog._groundwater_cache.store.async_save.await_args.args
    assert len(saved["stations"]) == 6
    assert datetime.fromisoformat(saved["loaded_at"]).tzinfo is not None
    catalog._client.async_get_active_groundwater_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_uses_a_fresh_stored_list() -> None:
    """Test a list stored within the day is not downloaded again."""
    cached = {
        "loaded_at": datetime.now(UTC).isoformat(),
        "stations": fixtures.piezo_stations(),
    }
    catalog = _catalog(cached=cached)

    result = await catalog.async_search_stations(
        GROUNDWATER, "Schorbach", **STRASBOURG, limit=3
    )

    assert [s.station_id for s in result] == [fixtures.SCHORBACH]
    catalog._client.async_get_all_groundwater_stations.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_keeps_the_stale_list_when_the_download_fails() -> None:
    """Test an old stored list beats no list."""
    cached = {
        "loaded_at": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
        "stations": fixtures.piezo_stations(),
    }
    catalog = _catalog(cached=cached)
    catalog._client.async_get_all_groundwater_stations = AsyncMock(
        side_effect=HubeauConnectionError("down")
    )

    result = await catalog.async_search_stations(
        GROUNDWATER, "Schorbach", **STRASBOURG, limit=3
    )

    assert [s.station_id for s in result] == [fixtures.SCHORBACH]


@pytest.mark.asyncio
async def test_search_without_any_list_reports_the_failure() -> None:
    """Test a failed first download is an error for the setup dialog."""
    catalog = _catalog()
    catalog._client.async_get_all_groundwater_stations = AsyncMock(
        side_effect=HubeauConnectionError("down")
    )

    with pytest.raises(HubeauConnectionError):
        await catalog.async_search_stations(
            GROUNDWATER, "Schorbach", **STRASBOURG, limit=3
        )


@pytest.mark.asyncio
async def test_search_has_a_time_budget() -> None:
    """Test a hanging download becomes a connection error."""

    async def hang() -> list:
        await asyncio.sleep(10)
        return []

    catalog = _catalog()
    catalog._client.async_get_all_groundwater_stations = hang

    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.catalog."
            "GROUNDWATER_SEARCH_BUDGET_SECONDS",
            0.01,
        ),
        pytest.raises(HubeauConnectionError, match="did not answer"),
    ):
        await catalog.async_search_stations(
            GROUNDWATER, "Schorbach", **STRASBOURG, limit=3
        )


# --- API: the whole-country list ----------------------------------------------


def test_france_is_covered_by_24_boxes_without_gaps() -> None:
    """Test the boxes touch each other and cover metropolitan France."""
    from custom_components.hydro_monitor.providers.hubeau.const import FRANCE_TILES

    assert len(FRANCE_TILES) == 24
    assert min(t[0] for t in FRANCE_TILES) <= -5.0  # Brittany
    assert max(t[2] for t in FRANCE_TILES) >= 9.6  # Corsica
    assert min(t[1] for t in FRANCE_TILES) <= 41.3
    assert max(t[3] for t in FRANCE_TILES) >= 51.1  # Dunkirk
    area = sum((t[2] - t[0]) * (t[3] - t[1]) for t in FRANCE_TILES)
    box = (
        (max(t[2] for t in FRANCE_TILES) - min(t[0] for t in FRANCE_TILES))
        * (max(t[3] for t in FRANCE_TILES) - min(t[1] for t in FRANCE_TILES))
    )
    assert area == pytest.approx(box)


@pytest.mark.asyncio
async def test_an_overflowing_area_is_split_in_four() -> None:
    """Test more than 20000 rows (the API's limit) split the area."""
    full = _data([{"code_bss": "X/1", "latitude": 1.0, "longitude": 1.0}], next_page="n")
    quarters = [
        _data([{"code_bss": f"Q{index}/1", "latitude": 1.0, "longitude": 1.0}])
        for index in range(4)
    ]
    client, session = _client(full, *quarters)

    result = await client.async_get_active_groundwater_stations((0, 0, 4, 4))

    assert set(result) == {f"Q{index}/1" for index in range(4)}
    boxes = [call["params"]["bbox"] for call in session.calls]
    assert boxes[0] == "0,0,4,4"
    assert set(boxes[1:]) == {"0,0,2.0,2.0", "2.0,0,4,2.0", "0,2.0,2.0,4", "2.0,2.0,4,4"}
    # The area is asked once per part, never paged (page 2 is refused).
    assert all("page" not in call["params"] for call in session.calls)


@pytest.mark.asyncio
async def test_the_country_list_asks_every_box_then_the_details() -> None:
    """Test the whole-country list: 24 boxes, then the stations by code."""
    from custom_components.hydro_monitor.providers.hubeau.const import FRANCE_TILES

    rows = [{"code_bss": "A/1", "latitude": 48.0, "longitude": 7.0}]
    empty = _data([])
    answers = [_data(rows) if index == 5 else empty for index in range(24)]
    client, session = _client(*answers, _data([_raw_station(fixtures.SCHORBACH)]))

    stations = await client.async_get_all_groundwater_stations()

    assert [s["code_bss"] for s in stations] == [fixtures.SCHORBACH]
    boxes = [call["params"]["bbox"] for call in session.calls[:24]]
    assert len(set(boxes)) == len(FRANCE_TILES) == 24
    assert session.calls[24]["url"].endswith("/stations")
    assert session.calls[24]["params"]["code_bss"] == "A/1"
    assert all(call["timeout"] == 12 for call in session.calls)


@pytest.mark.asyncio
async def test_details_requests_run_in_parallel_but_not_unbounded() -> None:
    """Test no more than four requests are in flight at once."""
    import asyncio

    in_flight = 0
    peak = 0

    class _Slow(HubeauClient):
        async def _get_json(self, *_args: object, **_kwargs: object) -> dict:
            nonlocal in_flight, peak
            in_flight += 1
            peak = max(peak, in_flight)
            await asyncio.sleep(0.01)
            in_flight -= 1
            return {"data": []}

    client = _Slow(MagicMock())

    await client.async_get_groundwater_stations([f"{i:05d}X0001/F" for i in range(500)])

    assert 1 < peak <= 4


@pytest.mark.asyncio
async def test_bulk_requests_give_up_on_a_hang_sooner_and_retry_more() -> None:
    """Test the catalog requests use a 12 s timeout and up to three attempts."""
    client, session = _client(
        TimeoutError(), TimeoutError(), fixtures.load("piezo_active.json")
    )

    active = await client.async_get_active_groundwater_stations(fixtures.PIEZO_BBOX)

    assert len(active) == 6
    assert [call["timeout"] for call in session.calls] == [12, 12, 12]


@pytest.mark.asyncio
async def test_a_single_station_request_keeps_the_normal_timeout() -> None:
    """Test the coordinator's request is not given the catalog's short timeout."""
    client, session = _client(
        _data(fixtures.piezo_series(fixtures.SCHORBACH)),
    )

    await client.async_get_groundwater_series(fixtures.SCHORBACH)

    assert session.calls[0]["timeout"] == 15


# --- fetcher -----------------------------------------------------------------


def _station() -> HydroStation:
    return groundwater_station_from_hubeau(_raw_station(fixtures.SCHORBACH))


@pytest.mark.asyncio
async def test_fetcher_maps_the_series_with_the_station_ground_level() -> None:
    """Test one request gives value, trends and depth."""
    client = MagicMock()
    client.async_get_groundwater_series = AsyncMock(
        return_value=fixtures.piezo_series(fixtures.SCHORBACH)
    )

    observation = await HubeauGroundwaterFetcher(client, _station()).async_update()

    client.async_get_groundwater_series.assert_awaited_once_with(fixtures.SCHORBACH)
    assert observation.value is not None
    assert observation.depth_below_ground.value == pytest.approx(
        302.28 - observation.value, abs=0.001
    )
    assert observation.change_7d is not None


@pytest.mark.asyncio
async def test_fetcher_failure_is_an_error_for_the_coordinator() -> None:
    """Test a failed request is not hidden (there is no fallback data)."""
    client = MagicMock()
    client.async_get_groundwater_series = AsyncMock(
        side_effect=HubeauConnectionError("down")
    )

    with pytest.raises(HubeauConnectionError):
        await HubeauGroundwaterFetcher(client, _station()).async_update()


# --- provider ----------------------------------------------------------------


def test_the_provider_offers_groundwater() -> None:
    """Test groundwater is a Hub'Eau measurement type."""
    assert GROUNDWATER in HUBEAU_PROVIDER.measurement_types


def test_depth_sensor_only_on_groundwater_entries() -> None:
    """Test sensors per type: water level and discharge have no depth."""
    groundwater = HUBEAU_PROVIDER.sensor_keys(GROUNDWATER)
    water_level = HUBEAU_PROVIDER.sensor_keys(HydroMeasurementType.WATER_LEVEL)
    discharge = HUBEAU_PROVIDER.sensor_keys(HydroMeasurementType.DISCHARGE)

    assert "depth_below_ground" in groundwater
    assert water_level == discharge
    assert groundwater == (
        water_level - {"change_1h", "percentile_rank", "history_class"}
    ) | {"depth_below_ground"}
    assert "depth_below_ground" not in water_level
    # Hourly values, mostly updated once a day: no 1-hour trend, no ranking yet.
    for key in ("change_1h", "percentile_rank", "history_class"):
        assert key in water_level
        assert key not in groundwater


def test_the_fetcher_matches_the_type() -> None:
    """Test groundwater gets its own fetcher, the others the hydrometry one."""
    from custom_components.hydro_monitor.providers.hubeau.fetcher import (
        HubeauObservationFetcher,
    )

    station = _station()
    with patch(
        "custom_components.hydro_monitor.providers.hubeau.provider."
        "async_get_clientsession"
    ):
        groundwater = HUBEAU_PROVIDER.create_fetcher(MagicMock(), station, GROUNDWATER)
        level = HUBEAU_PROVIDER.create_fetcher(
            MagicMock(), station, HydroMeasurementType.WATER_LEVEL
        )

    assert isinstance(groundwater, HubeauGroundwaterFetcher)
    assert isinstance(level, HubeauObservationFetcher)


@pytest.mark.asyncio
async def test_get_station_tells_groundwater_by_the_slash() -> None:
    """Test a BSS code goes to piezometry, a hydrometry code to hydrometry."""
    with (
        patch(
            "custom_components.hydro_monitor.providers.hubeau.provider."
            "async_get_clientsession"
        ),
        patch(
            "custom_components.hydro_monitor.providers.hubeau.provider.HubeauClient"
        ) as client,
    ):
        client.return_value.async_get_groundwater_station = AsyncMock(
            return_value=_raw_station(fixtures.SCHORBACH)
        )

        station = await HUBEAU_PROVIDER.get_station(MagicMock(), fixtures.SCHORBACH)

    assert station.measurement_types == (GROUNDWATER,)
    assert station.station_id == fixtures.SCHORBACH
    client.return_value.async_get_groundwater_station.assert_awaited_once_with(
        fixtures.SCHORBACH
    )
    assert isinstance(HubeauClient, type)
