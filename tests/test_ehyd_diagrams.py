"""Tests for the eHYD diagram endpoints: history, thresholds and statistics."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.hydro_monitor.models import HydroMeasurementType, HydroStation
from custom_components.hydro_monitor.providers.ehyd import mapper
from custom_components.hydro_monitor.providers.ehyd.api import (
    EhydClient,
    EhydConnectionError,
    EhydResponseError,
)
from custom_components.hydro_monitor.providers.ehyd.const import (
    DIAGRAM_GROUNDWATER,
    DIAGRAM_GROUNDWATER_LONGTERM,
    DIAGRAM_SURFACE,
)
from custom_components.hydro_monitor.providers.ehyd.fetcher import EhydObservationFetcher
from custom_components.hydro_monitor.providers.reference import history_class, rank
from tests import ehyd_fixtures as fixtures
from tests.test_hubeau_api import _FakeSession, _status_error

DISCHARGE = HydroMeasurementType.DISCHARGE
GROUNDWATER = HydroMeasurementType.GROUNDWATER_LEVEL
FETCHER = "custom_components.hydro_monitor.providers.ehyd.fetcher"
NOW = fixtures.DIAGRAM_CAPTURED_AT


# ---- client ----


def _client(*responses) -> tuple[EhydClient, _FakeSession]:
    session = _FakeSession(*responses)
    return EhydClient(session, retry_delay=0), session  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_diagram_is_asked_by_station_number() -> None:
    client, session = _client(fixtures.diagram("diagram_pegel_q"))

    data = await client.async_get_diagram(DIAGRAM_SURFACE, "200014")

    assert data is not None and data["messstelle"] == "Bangs"
    assert session.calls[0]["url"] == "https://ehyd.gv.at/services/Diagram/pegelBgis"
    assert session.calls[0]["params"] == {"hzbnr": "200014"}


@pytest.mark.asyncio
async def test_an_unknown_station_has_no_diagram() -> None:
    """The service answers 200 with an empty body (None) for an unknown gauge."""
    client, _ = _client(None)

    assert await client.async_get_diagram(DIAGRAM_SURFACE, "999999999") is None


@pytest.mark.asyncio
async def test_a_diagram_request_is_retried_like_the_others() -> None:
    client, session = _client(_status_error(503), ValueError("<html>"), {"a": 1})

    assert await client.async_get_diagram(DIAGRAM_GROUNDWATER, "347179") == {"a": 1}
    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_a_diagram_that_is_not_an_object_is_an_error() -> None:
    client, _ = _client([1, 2])

    with pytest.raises(EhydResponseError, match="not an object"):
        await client.async_get_diagram(DIAGRAM_SURFACE, "200014")


@pytest.mark.asyncio
async def test_only_digits_reach_the_diagram_url() -> None:
    client, session = _client()

    with pytest.raises(EhydResponseError, match="Invalid station number"):
        await client.async_get_diagram(DIAGRAM_SURFACE, "1&x=2")

    assert session.calls == []


# ---- mapper ----


def test_the_surface_diagram_becomes_utc_points() -> None:
    points = mapper.points_from_surface_diagram(fixtures.diagram("diagram_pegel_q"))

    assert len(points) == 889
    # 18:35 on 6 December is Central European Time (UTC+1).
    assert points[0] == (datetime(2026, 12, 6, 17, 35, tzinfo=UTC), 69.1)
    assert points[-1] == (datetime(2026, 12, 13, 17, 35, tzinfo=UTC), 70.8)


def test_the_diagram_times_follow_summer_time_and_drop_the_seconds() -> None:
    points = mapper.points_from_surface_diagram(
        {
            "categories": ["2026-07-01 12:00:05", "2026-07-01 12:30:00", "x", None],
            "data": [1.5, "2.5", 3.0, 4.0],
        }
    )

    assert points == [
        (datetime(2026, 7, 1, 10, 0, tzinfo=UTC), 1.5),  # UTC+2
        (datetime(2026, 7, 1, 10, 30, tzinfo=UTC), 2.5),
    ]


@pytest.mark.parametrize("data", [{}, {"categories": None, "data": None}, {"data": []}])
def test_a_diagram_without_values_has_no_points(data: dict) -> None:
    assert mapper.points_from_surface_diagram(data) == []
    assert mapper.points_from_groundwater_diagram(
        {"points_in_time": None, "values": None}
    ) == []


def test_the_groundwater_diagram_becomes_daily_points() -> None:
    points = mapper.points_from_groundwater_diagram(
        fixtures.diagram("diagram_groundwater_30d")
    )

    # 30 days; the newest has no value yet.
    assert len(points) == 29
    assert points[0] == (datetime(2026, 11, 14, tzinfo=UTC), 578.83)
    assert points[-1] == (datetime(2026, 12, 12, tzinfo=UTC), 578.59)


def test_the_marks_of_a_gauge_drop_the_one_that_does_not_exist() -> None:
    assert mapper.thresholds_from_diagram(fixtures.diagram("diagram_pegel_q")) == {
        "low_water": 97.75,
        "mean_water": 498.0,
        "elevated_mean_water": 845.0,
        "flood_1": 1500.0,
        "flood_2": 1825.0,
    }  # hochwasser3 is 100000: there is no third mark
    assert mapper.thresholds_from_diagram({"niedrigwasser": "x", "hochwasser1": None}) == {}


def test_the_statistics_place_a_groundwater_level_among_the_years() -> None:
    reference, error = mapper.reference_from_longterm(
        fixtures.diagram("diagram_longterm_long"), date(2026, 12, 12), "m ü.A"
    )

    assert error is None and reference is not None
    assert reference.years == 30.0
    assert reference.minimum == 577.825 and reference.maximum == 580.119
    assert reference.median == 579.409  # the mean: the service has no median
    assert reference.percentiles == (
        (0.0, 577.825),
        (5.0, 578.504),
        (50.0, 579.409),
        (95.0, 580.037),
        (100.0, 580.119),
    )
    assert reference.maximum_date == date(2023, 12, 12)
    assert reference.reliable_up_to == 95.0
    # 578.59 m is just above the 5th percentile of the day: low.
    value = rank(reference, 578.59)
    assert 5 < value < 10 and history_class(value) == "low"
    assert history_class(rank(reference, 577.0)) == "very_low"


def test_29_february_uses_28_february() -> None:
    reference, _ = mapper.reference_from_longterm(
        fixtures.diagram("diagram_longterm_long"), date(2024, 2, 29), "m"
    )
    february_28, _ = mapper.reference_from_longterm(
        fixtures.diagram("diagram_longterm_long"), date(2025, 2, 28), "m"
    )

    assert reference is not None and february_28 is not None
    assert reference.percentiles == february_28.percentiles
    assert reference.maximum_date.day == 28


def test_a_young_station_has_no_statistics_and_says_why() -> None:
    reference, error = mapper.reference_from_longterm(
        fixtures.diagram("diagram_longterm_young"), date(2026, 12, 12), "m ü.A"
    )

    assert reference is None
    assert error is not None and "no statistics" in error and "3 years" in error


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (None, "no statistics for this station"),
        ({"data_from": None}, "does not say which years"),
        ({"data_from": 2024}, "only 2 years"),
        ({"p5_data": [900.0] * 365}, "inconsistent"),
    ],
)
def test_statistics_that_cannot_be_used_say_why(change, message: str) -> None:
    data = dict(fixtures.diagram("diagram_longterm_long"))

    if change is None:
        data = {}
    else:
        data.update(change)

    if message == "only 2 years":
        data["data_till"] = 2025

    reference, error = mapper.reference_from_longterm(data, date(2026, 12, 12), "m")

    assert reference is None and error is not None and message in error


# ---- fetcher ----


def _station(station_id: str, measurement_type: HydroMeasurementType) -> HydroStation:
    return HydroStation(
        provider="ehyd",
        station_id=station_id,
        name="Station",
        measurement_types=(measurement_type,),
    )


def _row(value: float, when: datetime, parameter: str = "Q") -> dict:
    """A surface row of Bangs with another value and time."""
    properties = fixtures.row(fixtures.surface(), fixtures.BANGS)["properties"]

    return {
        "properties": {
            **properties,
            "wert": value,
            "zeitpunkt": when.isoformat(),
            "parameter": parameter,
        }
    }


def _groundwater_row(value: float, day: str) -> dict:
    properties = fixtures.row(fixtures.groundwater(), fixtures.ACHAU)["properties"]

    return {"properties": {**properties, "wert": value, "zeitpunkt": day}}


def _diagram_client(row: dict, **answers) -> MagicMock:
    """A client answering the row and the diagram of each kind in `answers`."""
    client = MagicMock()
    client.async_get_station = AsyncMock(return_value=row)

    async def diagram(kind: str, _hzbnr: str):
        answer = answers.get(kind)

        if isinstance(answer, Exception):
            raise answer

        return answer

    client.async_get_diagram = AsyncMock(side_effect=diagram)

    return client


@pytest.mark.asyncio
async def test_a_new_gauge_has_trends_and_thresholds_at_once() -> None:
    client = _diagram_client(
        _row(70.8, datetime(2026, 12, 13, 17, 35, tzinfo=UTC)),
        pegelBgis=fixtures.diagram("diagram_pegel_q"),
    )
    fetcher = EhydObservationFetcher(client, _station("200014", DISCHARGE), DISCHARGE)

    observation = await fetcher.async_update()

    assert observation.value == 70.8
    assert observation.sample_count > 200  # seven days, thinned to half-hour pace
    assert observation.change_1d is not None  # no warm-up
    assert observation.change_7d is not None
    assert observation.minimum_30d is not None and observation.maximum_30d is not None
    assert observation.thresholds is not None
    assert observation.thresholds["low_water"] == 97.75
    assert observation.reference is None and observation.reference_error is None


@pytest.mark.asyncio
async def test_the_diagram_is_asked_once_a_day_not_every_update() -> None:
    client = _diagram_client(
        _row(70.8, datetime(2026, 12, 13, 17, 35, tzinfo=UTC)),
        pegelBgis=fixtures.diagram("diagram_pegel_q"),
    )
    fetcher = EhydObservationFetcher(client, _station("200014", DISCHARGE), DISCHARGE)

    await fetcher.async_update()
    await fetcher.async_update()
    assert client.async_get_diagram.await_count == 1

    with patch(f"{FETCHER}.time.monotonic", return_value=1e9):  # a day later
        await fetcher.async_update()

    assert client.async_get_diagram.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [EhydConnectionError("down"), EhydResponseError("html")])
async def test_a_failing_diagram_never_fails_the_update(error: Exception) -> None:
    now = datetime(2026, 12, 13, 17, 35, tzinfo=UTC)
    client = _diagram_client(_row(70.8, now), pegelBgis=error)
    fetcher = EhydObservationFetcher(client, _station("200014", DISCHARGE), DISCHARGE)

    observation = await fetcher.async_update()

    assert observation.value == 70.8 and observation.sample_count == 1
    assert observation.thresholds is None

    # Asked again after an hour, not at every update.
    await fetcher.async_update()
    assert client.async_get_diagram.await_count == 1
    with patch(f"{FETCHER}.time.monotonic", return_value=1e9):
        await fetcher.async_update()
    assert client.async_get_diagram.await_count == 2


@pytest.mark.asyncio
async def test_a_hanging_diagram_ends_at_its_budget() -> None:
    client = _diagram_client(_row(70.8, datetime(2026, 12, 13, 17, 35, tzinfo=UTC)))

    async def hang(*_args: object) -> dict:
        await asyncio.sleep(10)
        return {}

    client.async_get_diagram = hang
    fetcher = EhydObservationFetcher(client, _station("200014", DISCHARGE), DISCHARGE)

    with patch(f"{FETCHER}.DIAGRAM_BUDGET_SECONDS", 0.01):
        observation = await fetcher.async_update()

    assert observation.value == 70.8


@pytest.mark.asyncio
async def test_a_gauge_without_a_diagram_carries_on_with_its_own_history() -> None:
    client = _diagram_client(_row(5.0, datetime(2026, 12, 13, 17, 35, tzinfo=UTC)))
    fetcher = EhydObservationFetcher(client, _station("200014", DISCHARGE), DISCHARGE)

    observation = await fetcher.async_update()  # the answer is empty (None)

    assert observation.sample_count == 1 and observation.change_1d is None


@pytest.mark.asyncio
async def test_groundwater_is_placed_among_the_years() -> None:
    client = _diagram_client(
        _groundwater_row(578.59, "2026-12-12"),
        grundwasserBgis=fixtures.diagram("diagram_groundwater_30d"),
        grundwasserLongtermBgis=fixtures.diagram("diagram_longterm_long"),
    )
    fetcher = EhydObservationFetcher(
        client, _station("347179", GROUNDWATER), GROUNDWATER
    )

    observation = await fetcher.async_update()

    assert observation.value == 578.59
    assert observation.sample_count == 29  # the 30 days, in one go
    assert observation.change_1d == pytest.approx(578.59 - 578.67, abs=0.2)
    assert observation.reference is not None and observation.reference_error is None
    assert 5 < rank(observation.reference, observation.value) < 10
    kinds = [call.args[0] for call in client.async_get_diagram.await_args_list]
    assert kinds == [DIAGRAM_GROUNDWATER, DIAGRAM_GROUNDWATER_LONGTERM]

    await fetcher.async_update()  # the same day: the statistics are not asked again
    assert client.async_get_diagram.await_count == 2


@pytest.mark.asyncio
async def test_a_young_groundwater_station_says_why_it_has_no_class() -> None:
    client = _diagram_client(
        _groundwater_row(893.94, "2026-12-12"),
        grundwasserLongtermBgis=fixtures.diagram("diagram_longterm_young"),
    )
    fetcher = EhydObservationFetcher(
        client, _station("360669", GROUNDWATER), GROUNDWATER
    )

    observation = await fetcher.async_update()

    assert observation.reference is None
    assert observation.reference_error is not None
    assert "no statistics" in observation.reference_error


@pytest.mark.asyncio
async def test_statistics_that_cannot_be_read_keep_the_last_reference() -> None:
    client = _diagram_client(
        _groundwater_row(578.59, "2026-12-12"),
        grundwasserLongtermBgis=fixtures.diagram("diagram_longterm_long"),
    )
    fetcher = EhydObservationFetcher(
        client, _station("347179", GROUNDWATER), GROUNDWATER
    )
    assert (await fetcher.async_update()).reference is not None

    client.async_get_station.return_value = _groundwater_row(578.7, "2026-12-13")

    async def broken(kind: str, _hzbnr: str):
        raise EhydConnectionError("down")

    client.async_get_diagram = AsyncMock(side_effect=broken)
    observation = await fetcher.async_update()  # a new day, the service is down

    assert observation.reference is not None  # yesterday's table
    assert observation.reference_error is None
