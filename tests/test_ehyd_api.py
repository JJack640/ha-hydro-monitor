"""Tests for the eHYD client."""

from typing import Any

import pytest
from aiohttp import ClientError

from custom_components.hydro_monitor.providers.base import ProviderError
from custom_components.hydro_monitor.providers.ehyd.api import (
    USER_AGENT,
    EhydClient,
    EhydConnectionError,
    EhydError,
    EhydResponseError,
)
from tests import ehyd_fixtures as fixtures
from tests.test_hubeau_api import _FakeResponse, _FakeSession, _status_error

BASE = "https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1"
SURFACE = "i000501:pegel_aktuell"


def _client(*responses: Any) -> tuple[EhydClient, _FakeSession]:
    session = _FakeSession(*responses)
    return EhydClient(session, retry_delay=0), session  # type: ignore[arg-type]


def test_errors_are_provider_errors() -> None:
    for error in (EhydError, EhydConnectionError, EhydResponseError):
        assert issubclass(error, ProviderError)


@pytest.mark.asyncio
async def test_all_stations_are_one_request() -> None:
    """Test the whole country comes in one request, no paging parameters."""
    client, session = _client(fixtures.collection(fixtures.surface()))

    rows = await client.async_get_stations(SURFACE)

    assert len(rows) == 300
    (call,) = session.calls
    assert call["url"] == f"{BASE}/collections/{SURFACE}/items"
    assert call["params"] == {"f": "json"}
    assert call["headers"] == {"Accept": "application/json", "User-Agent": USER_AGENT}
    assert call["timeout"] == 15
    assert not any(character.isdigit() for character in USER_AGENT)


@pytest.mark.asyncio
async def test_one_station_is_asked_with_a_filter() -> None:
    client, session = _client(fixtures.answer("station_surface"))

    row = await client.async_get_station(SURFACE, "200014")

    assert row["properties"]["messstelle"] == "Bangs"
    (call,) = session.calls
    assert call["params"] == {
        "f": "json",
        "filter": "hzbnr=200014",
        "filter-lang": "cql2-text",
    }


@pytest.mark.asyncio
async def test_an_unknown_station_is_none() -> None:
    client, _ = _client(fixtures.answer("station_unknown"))

    assert await client.async_get_station(SURFACE, "999999") is None


@pytest.mark.asyncio
async def test_a_station_number_must_be_digits() -> None:
    """Test nothing but digits ever reaches the filter."""
    client, session = _client()

    for bad in ("", "1 OR 1=1", "20001x", "-5", "200014;"):
        with pytest.raises(EhydResponseError, match="Invalid station number"):
            await client.async_get_station(SURFACE, bad)

    assert session.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 501])
async def test_a_refused_filter_falls_back_to_the_whole_collection(status: int) -> None:
    """Test a service that does not know the filter still works (17 KB instead of 1)."""
    client, session = _client(
        _status_error(status), fixtures.collection(fixtures.surface())
    )

    row = await client.async_get_station(SURFACE, "200014")

    assert row["properties"]["messstelle"] == "Bangs"
    assert "filter" in session.calls[0]["params"]
    assert session.calls[1]["params"] == {"f": "json"}


@pytest.mark.asyncio
async def test_a_missing_station_in_the_fallback_is_none() -> None:
    client, _ = _client(_status_error(400), fixtures.collection(fixtures.surface()))

    assert await client.async_get_station(SURFACE, "999999") is None


@pytest.mark.asyncio
async def test_other_client_errors_are_not_worked_around() -> None:
    client, session = _client(_status_error(404))

    with pytest.raises(EhydConnectionError) as error:
        await client.async_get_station(SURFACE, "200014")

    assert error.value.status == 404
    assert len(session.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_server_errors_are_retried(status: int) -> None:
    client, session = _client(_status_error(status), fixtures.answer("station_surface"))

    assert await client.async_get_station(SURFACE, "200014")
    assert len(session.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError(), ClientError("reset")])
async def test_a_hanging_request_is_retried(error: Exception) -> None:
    client, session = _client(error, fixtures.answer("station_surface"))

    assert await client.async_get_station(SURFACE, "200014")
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_three_failures_give_up() -> None:
    client, session = _client(TimeoutError(), TimeoutError(), TimeoutError())

    with pytest.raises(EhydConnectionError):
        await client.async_get_stations(SURFACE)

    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_retries_wait_longer_each_time(monkeypatch) -> None:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.ehyd.api.asyncio.sleep", fake_sleep
    )
    session = _FakeSession(
        _status_error(503), _status_error(503), fixtures.collection([])
    )

    await EhydClient(session).async_get_stations(SURFACE)  # type: ignore[arg-type]

    assert waits == [2.0, 4.0]


@pytest.mark.asyncio
async def test_a_web_page_instead_of_data_is_retried_then_explained() -> None:
    client, session = _client(*(_FakeResponse(ValueError("<html>")) for _ in range(3)))

    with pytest.raises(EhydResponseError, match="web page instead of data"):
        await client.async_get_stations(SURFACE)

    assert len(session.calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [[], "text", None, {}, {"features": "x"}])
async def test_an_answer_without_a_feature_list_is_rejected(payload: object) -> None:
    client, _ = _client(payload)

    with pytest.raises(EhydResponseError):
        await client.async_get_stations(SURFACE)


@pytest.mark.asyncio
async def test_rows_that_are_not_objects_are_dropped() -> None:
    client, _ = _client({"features": [{"properties": {"hzbnr": 1}}, "x", None, 3]})

    assert await client.async_get_stations(SURFACE) == [{"properties": {"hzbnr": 1}}]
