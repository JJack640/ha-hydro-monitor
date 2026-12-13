"""Tests for the Rijkswaterstaat API client."""

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientError, ClientResponseError

from custom_components.hydro_monitor.models import HydroMeasurementType
from custom_components.hydro_monitor.providers.base import ProviderError
from custom_components.hydro_monitor.providers.rws.api import (
    USER_AGENT,
    RwsClient,
    RwsConnectionError,
    RwsError,
    RwsResponseError,
)
from tests import rws_fixtures as fixtures

BASE = "https://ddapi20-waterwebservices.rijkswaterstaat.nl"
LEVEL = HydroMeasurementType.WATER_LEVEL
DISCHARGE = HydroMeasurementType.DISCHARGE


class _FakeResponse:
    """Minimal async-context-manager stand-in for an aiohttp response."""

    def __init__(self, payload: Any = None, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status >= 400:
            request_info = MagicMock()
            request_info.real_url = BASE
            raise ClientResponseError(request_info, (), status=self.status, message="bad")

    async def json(self, content_type: str | None = None) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    """Records every POST and replays queued responses."""

    def __init__(self, *responses: Any) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def post(self, url: object, **kwargs: Any) -> _FakeResponse:
        self.calls.append({"url": str(url), **kwargs})
        response = self._responses.pop(0)

        if isinstance(response, Exception):
            raise response

        return response


def _client(*responses: Any) -> tuple[RwsClient, _FakeSession]:
    session = _FakeSession(*responses)
    return RwsClient(session, retry_delay=0), session  # type: ignore[arg-type]


def _captured(name: str) -> _FakeResponse:
    captured = fixtures.error(name)
    return _FakeResponse(captured["body"], captured["status"])


def test_errors_are_provider_errors() -> None:
    for error in (RwsError, RwsConnectionError, RwsResponseError):
        assert issubclass(error, ProviderError)


@pytest.mark.asyncio
async def test_catalog_request_and_shape() -> None:
    client, session = _client(_FakeResponse(fixtures.catalog()))

    catalog = await client.async_get_catalog()

    assert len(catalog["LocatieLijst"]) == 8
    (call,) = session.calls
    assert call["url"] == f"{BASE}/METADATASERVICES/OphalenCatalogus"
    assert call["json"] == {
        "CatalogusFilter": {"Compartimenten": True, "Grootheden": True, "Eenheden": True}
    }
    assert call["headers"] == {"Accept": "application/json", "User-Agent": USER_AGENT}
    assert call["timeout"] == 30
    assert not any(character.isdigit() for character in USER_AGENT)


@pytest.mark.asyncio
async def test_a_catalog_without_lists_is_an_error() -> None:
    client, _ = _client(_FakeResponse({"LocatieLijst": []}))

    with pytest.raises(RwsResponseError, match="catalogue"):
        await client.async_get_catalog()


@pytest.mark.asyncio
async def test_latest_request_names_locations_and_quantities() -> None:
    client, session = _client(_FakeResponse(fixtures.latest_all()))

    groups = await client.async_get_latest(["yerseke", fixtures.LOBITH], [LEVEL, DISCHARGE])

    assert len(groups) == 60
    (call,) = session.calls
    assert call["url"] == f"{BASE}/ONLINEWAARNEMINGENSERVICES/OphalenLaatsteWaarnemingen"
    assert call["json"]["LocatieLijst"] == [{"Code": "yerseke"}, {"Code": fixtures.LOBITH}]
    assert call["json"]["AquoPlusWaarnemingMetadataLijst"] == [
        {
            "AquoMetadata": {
                "Compartiment": {"Code": "OW"},
                "Grootheid": {"Code": "WATHTE"},
                "Eenheid": {"Code": "cm"},
            }
        },
        {
            "AquoMetadata": {
                "Compartiment": {"Code": "OW"},
                "Grootheid": {"Code": "Q"},
                "Eenheid": {"Code": "m3/s"},
            }
        },
    ]


@pytest.mark.asyncio
async def test_series_request_asks_a_period_with_offsets() -> None:
    client, session = _client(
        _FakeResponse(fixtures.series(fixtures.LOBITH, "water_level"))
    )

    groups = await client.async_get_series(
        fixtures.LOBITH,
        LEVEL,
        datetime(2026, 11, 12, 18, 0, tzinfo=UTC),
        datetime(2026, 12, 13, 18, 0, tzinfo=UTC),
    )

    assert groups
    (call,) = session.calls
    assert call["url"] == f"{BASE}/ONLINEWAARNEMINGENSERVICES/OphalenWaarnemingen"
    assert call["json"]["Locatie"] == {"Code": fixtures.LOBITH}
    assert call["json"]["Periode"] == {
        "Begindatumtijd": "2026-11-12T18:00:00.000+00:00",
        "Einddatumtijd": "2026-12-13T18:00:00.000+00:00",
    }


@pytest.mark.asyncio
async def test_no_content_is_no_observations() -> None:
    """Test HTTP 204 (a combination without data in the period) is an empty list."""
    client, session = _client(_captured("no_content"))

    groups = await client.async_get_series(
        fixtures.LOBITH_HARBOUR, DISCHARGE, fixtures.CAPTURED_AT, fixtures.CAPTURED_AT
    )

    assert groups == []
    assert len(session.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "match"),
    [
        ("unknown_location", "nonexistent.station"),
        ("no_metadata", "minstens 1"),
        ("too_long", "maximaal aantal"),
    ],
)
async def test_a_refused_request_is_explained_and_not_retried(name: str, match: str) -> None:
    """Test HTTP 400 names the reason from the body, and waiting does not help."""
    client, session = _client(_captured(name), _captured(name))

    with pytest.raises(RwsResponseError, match=match):
        await client.async_get_latest(["x"], [LEVEL])

    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_a_failure_in_a_good_status_is_explained() -> None:
    client, session = _client(
        _FakeResponse({"Succesvol": False, "Foutmelding": "Het gaat mis"})
    )

    with pytest.raises(RwsResponseError, match="Het gaat mis"):
        await client.async_get_latest(["x"], [LEVEL])

    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_a_400_without_a_reason_still_raises() -> None:
    client, _ = _client(_FakeResponse(ValueError("not json"), 400))

    with pytest.raises(RwsResponseError, match="refused"):
        await client.async_get_latest(["x"], [LEVEL])


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [500, 503, 429])
async def test_a_server_error_is_retried_then_a_connection_error(status: int) -> None:
    client, session = _client(*[_FakeResponse({}, status) for _ in range(3)])

    with pytest.raises(RwsConnectionError, match=str(status)) as raised:
        await client.async_get_latest(["x"], [LEVEL])

    assert len(session.calls) == 3
    assert raised.value.status == status


@pytest.mark.asyncio
async def test_a_server_error_that_passes_is_hidden() -> None:
    client, session = _client(
        _FakeResponse({}, 503), _FakeResponse(fixtures.latest_all())
    )

    assert await client.async_get_latest(["x"], [LEVEL])
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_a_client_error_status_is_not_retried() -> None:
    client, session = _client(_FakeResponse({}, 404), _FakeResponse({}, 404))

    with pytest.raises(RwsConnectionError, match="404"):
        await client.async_get_latest(["x"], [LEVEL])

    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_timeouts_and_connection_errors_are_retried() -> None:
    client, session = _client(
        TimeoutError(), ClientError("reset"), _FakeResponse(fixtures.latest_all())
    )

    assert await client.async_get_latest(["x"], [LEVEL])
    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_a_web_page_instead_of_data_is_retried_and_explained() -> None:
    client, session = _client(*[_FakeResponse(ValueError("html")) for _ in range(3)])

    with pytest.raises(RwsResponseError, match="web page"):
        await client.async_get_latest(["x"], [LEVEL])

    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_an_answer_without_the_list_is_an_error() -> None:
    client, _ = _client(_FakeResponse({"Succesvol": True}))

    with pytest.raises(RwsResponseError, match="list of observations"):
        await client.async_get_latest(["x"], [LEVEL])


@pytest.mark.asyncio
async def test_backoff_doubles(monkeypatch) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("custom_components.hydro_monitor.providers.rws.api.asyncio.sleep", sleep)
    session = _FakeSession(*[_FakeResponse({}, 503) for _ in range(3)])
    client = RwsClient(session)  # type: ignore[arg-type]

    with pytest.raises(RwsConnectionError):
        await client.async_get_latest(["x"], [LEVEL])

    assert waits == [2.0, 4.0]
