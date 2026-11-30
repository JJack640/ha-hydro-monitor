"""Tests for the Hub'Eau API client."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiohttp import ClientError, ClientResponseError

from custom_components.hydro_monitor.providers.base import ProviderError
from custom_components.hydro_monitor.providers.hubeau.api import (
    USER_AGENT,
    HubeauClient,
    HubeauConnectionError,
    HubeauError,
    HubeauResponseError,
)
from tests import hubeau_fixtures as fixtures

BASE = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"


class _FakeResponse:
    """Minimal async-context-manager stand-in for an aiohttp response."""

    def __init__(self, payload: Any, status_error: Exception | None = None) -> None:
        self._payload = payload
        self._status_error = status_error

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self._status_error is not None:
            raise self._status_error

    async def json(self, content_type: str | None = None) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    """Records every GET and replays queued responses."""

    def __init__(self, *responses: Any) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def get(self, url: object, **kwargs: Any) -> _FakeResponse:
        self.calls.append({"url": str(url), **kwargs})
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if isinstance(response, _FakeResponse):
            return response
        return _FakeResponse(response)


def _client(*responses: Any) -> tuple[HubeauClient, _FakeSession]:
    session = _FakeSession(*responses)
    return HubeauClient(session, retry_delay=0), session  # type: ignore[arg-type]


def _status_error(status: int, message: str = "error") -> _FakeResponse:
    request_info = MagicMock()
    request_info.real_url = f"{BASE}/x"
    return _FakeResponse(
        {}, ClientResponseError(request_info, (), status=status, message=message)
    )


def _data(rows: list[dict[str, Any]], *, next_page: str | None = None) -> dict:
    return {"api_version": "2.0.1", "count": len(rows), "data": rows, "next": next_page}


def _param_time(call: dict[str, Any], name: str) -> datetime:
    return datetime.strptime(call["params"][name], "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=UTC
    )


def test_errors_are_provider_errors() -> None:
    """Test generic code can catch Hub'Eau failures as ProviderError."""
    for error in (HubeauError, HubeauConnectionError, HubeauResponseError):
        assert issubclass(error, ProviderError)


# --- requests ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_stations_in_radius_request() -> None:
    """Test the area query: centre, radius, in service, only the needed fields."""
    client, session = _client(fixtures.load("stations_radius.json"))

    stations = await client.async_get_stations_in_radius(48.58, 7.75, 200)

    assert len(stations) == 16
    (call,) = session.calls
    assert call["url"] == f"{BASE}/referentiel/stations"
    assert call["params"]["latitude"] == 48.58
    assert call["params"]["longitude"] == 7.75
    assert call["params"]["distance"] == 200
    assert call["params"]["en_service"] == 1
    assert call["params"]["page"] == 1
    assert "code_station" in call["params"]["fields"]
    # Not the 30 fields of a station record: the terms ask for field filters.
    assert call["params"]["fields"].count(",") < 12


@pytest.mark.asyncio
async def test_requests_identify_the_integration() -> None:
    """Test headers and the short timeout the hangs make necessary."""
    client, session = _client(_data([]))

    await client.async_get_stations_in_radius(48.0, 7.0, 25)

    (call,) = session.calls
    assert call["headers"] == {"Accept": "application/json", "User-Agent": USER_AGENT}
    assert call["timeout"] == 15
    assert not any(character.isdigit() for character in USER_AGENT)


@pytest.mark.asyncio
async def test_listing_follows_the_next_page() -> None:
    """Test a listing continues while the response names a next page."""
    page1 = fixtures.load("stations_radius_page1.json")
    page2 = {**fixtures.load("stations_radius_page2.json"), "next": None}
    assert page1["next"]
    client, session = _client(page1, page2)

    stations = await client.async_get_stations_in_radius(48.58, 7.75, 25)

    assert len(stations) == len(page1["data"]) + len(page2["data"])
    assert [call["params"]["page"] for call in session.calls] == [1, 2]


@pytest.mark.asyncio
async def test_listing_stops_without_a_next_page() -> None:
    """Test the last page ends the listing."""
    client, session = _client(_data([{"code_station": "A"}]))

    assert await client.async_get_stations_in_radius(0, 0, 1) == [{"code_station": "A"}]
    assert len(session.calls) == 1


@pytest.mark.asyncio
async def test_listing_is_bounded() -> None:
    """Test a service that always names a next page cannot loop forever."""
    client, session = _client(
        *[_data([{"code_station": str(i)}], next_page="more") for i in range(100)]
    )

    stations = await client.async_get_all_stations()

    assert len(stations) == len(session.calls) <= 20


@pytest.mark.asyncio
async def test_national_list_request() -> None:
    """Test the whole list of stations in service, without an area."""
    client, session = _client(_data([{"code_station": "A"}]))

    await client.async_get_all_stations()

    (call,) = session.calls
    assert call["params"]["en_service"] == 1
    assert "latitude" not in call["params"]
    assert call["params"]["size"] == 5000


@pytest.mark.asyncio
async def test_single_station() -> None:
    """Test one station by code."""
    client, session = _client(_data([{"code_station": fixtures.KEHL}]))

    station = await client.async_get_station(fixtures.KEHL)

    assert station["code_station"] == fixtures.KEHL
    assert session.calls[0]["params"]["code_station"] == fixtures.KEHL


@pytest.mark.asyncio
async def test_unknown_station_is_a_response_error() -> None:
    """Test the real answer for an unknown code: HTTP 200 and no rows."""
    unknown = fixtures.load("errors.json")["unknown_station_list"]
    assert unknown["status"] == 200 and unknown["body"]["data"] == []
    client, _ = _client(unknown["body"])

    with pytest.raises(HubeauResponseError, match="not found"):
        await client.async_get_station("ZZZZZZZZZZ")


@pytest.mark.asyncio
async def test_active_stations_in_radius_asks_for_the_last_hours() -> None:
    """Test the probe: quantity, area, a 3-hour window, only the station code."""
    client, session = _client(fixtures.load("probe_H.json"))

    active = await client.async_get_active_stations_in_radius(48.58, 7.75, 25, "H")

    assert active == fixtures.probe("H")
    (call,) = session.calls
    assert call["url"] == f"{BASE}/observations_tr"
    assert call["params"]["grandeur_hydro"] == "H"
    assert call["params"]["fields"] == "code_station"
    assert call["params"]["distance"] == 25
    age = datetime.now(UTC) - _param_time(call, "date_debut_obs")
    assert timedelta(hours=2, minutes=55) < age < timedelta(hours=3, minutes=5)


@pytest.mark.asyncio
async def test_active_stations_by_code_sends_the_codes_together() -> None:
    """Test several codes go in one request (code_entite takes a list)."""
    client, session = _client(
        _data([{"code_station": "A"}, {"code_station": "A"}, {"code_station": "B"}])
    )

    active = await client.async_get_active_stations(["A", "B", "C"], "Q")

    assert active == {"A", "B"}
    (call,) = session.calls
    assert call["params"]["code_entite"] == "A,B,C"
    assert call["params"]["grandeur_hydro"] == "Q"


@pytest.mark.asyncio
async def test_many_codes_are_split_into_requests() -> None:
    """Test a long list is cut so the URL stays under its length limit."""
    codes = [f"A{i:09d}" for i in range(250)]
    client, session = _client(
        _data([{"code_station": "A000000001"}]),
        _data([{"code_station": "A000000150"}]),
        _data([]),
    )

    active = await client.async_get_active_stations(codes, "H")

    assert active == {"A000000001", "A000000150"}
    sent = [call["params"]["code_entite"].split(",") for call in session.calls]
    assert [len(chunk) for chunk in sent] == [100, 100, 50]
    assert sum(sent, []) == codes
    assert all(len(",".join(chunk)) < 1500 for chunk in sent)


@pytest.mark.asyncio
async def test_latest_observation_request() -> None:
    """Test the newest row: one row, newest first, the needed fields."""
    client, session = _client(fixtures.load(f"latest_{fixtures.KEHL}_H.json"))

    row = await client.async_get_latest(fixtures.KEHL, "H")

    assert row == fixtures.latest(fixtures.KEHL, "H")
    (call,) = session.calls
    assert call["params"]["code_entite"] == fixtures.KEHL
    assert call["params"]["size"] == 1
    assert call["params"]["sort"] == "desc"
    assert "libelle_qualification_obs" in call["params"]["fields"]


@pytest.mark.asyncio
async def test_latest_observation_of_a_silent_station_is_none() -> None:
    """Test a station without observations gives None, not an error."""
    client, _ = _client(_data([]))

    assert await client.async_get_latest(fixtures.KEHL, "H") is None


@pytest.mark.asyncio
async def test_history_request_stays_inside_the_apis_limit() -> None:
    """Test 27 days, hourly, trimmed fields.

    The API refuses a start of 31 days or more with HTTP 400 (the real answer is
    in errors.json); 27 days also stay valid in a 28-day February.
    """
    refused = fixtures.load("errors.json")["start_older_than_a_month"]
    assert refused["status"] == 400
    client, session = _client(fixtures.load(f"history_{fixtures.KEHL}_H.json"))

    rows = await client.async_get_history(fixtures.KEHL, "H")

    assert rows == fixtures.history(fixtures.KEHL, "H")
    (call,) = session.calls
    assert call["params"]["timestep"] == 60
    assert call["params"]["fields"] == "code_station,date_obs,resultat_obs"
    age = datetime.now(UTC) - _param_time(call, "date_debut_obs")
    assert timedelta(days=26, hours=23) < age < timedelta(days=27, hours=1)


# --- failures ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_206_is_a_success() -> None:
    """Test the partial-content status (more pages follow) is no error."""
    # The fake session cannot return a status; raise_for_status only raises for
    # 400 and above, so a 206 reaches the JSON parsing like a 200.
    client, _ = _client(_data([{"code_station": "A"}]))

    assert await client.async_get_stations_in_radius(0, 0, 1)


@pytest.mark.asyncio
async def test_client_errors_are_not_retried() -> None:
    """Test HTTP 400 (the real "date too old" answer) fails at once."""
    client, session = _client(_status_error(400, "date can't be < 1 month from now"))

    with pytest.raises(HubeauConnectionError, match="HTTP 400"):
        await client.async_get_history(fixtures.KEHL, "H")

    assert len(session.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_server_errors_are_retried(status: int) -> None:
    """Test a busy or failing server gets another try."""
    client, session = _client(_status_error(status), _data([{"code_station": "A"}]))

    assert await client.async_get_stations_in_radius(0, 0, 1)
    assert len(session.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [TimeoutError(), ClientError("reset")])
async def test_a_hanging_request_is_retried(error: Exception) -> None:
    """Test the timeout (about one request in five to ten) is tried again."""
    client, session = _client(error, _data([{"code_station": "A"}]))

    assert await client.async_get_stations_in_radius(0, 0, 1)
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_two_failures_in_a_row_are_survived() -> None:
    """Test three attempts: the third one succeeds."""
    client, session = _client(TimeoutError(), TimeoutError(), _data([{"code_station": "A"}]))

    assert await client.async_get_stations_in_radius(0, 0, 1)
    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_three_failures_in_a_row_give_up() -> None:
    """Test three attempts only: the last failure is reported."""
    client, session = _client(TimeoutError(), TimeoutError(), TimeoutError(), _data([]))

    with pytest.raises(HubeauConnectionError):
        await client.async_get_stations_in_radius(0, 0, 1)

    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_retries_wait_longer_each_time(monkeypatch) -> None:
    """Test the pause doubles: 2 s, then 4 s (Hub'Eau answers 503 when asked fast)."""
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(
        "custom_components.hydro_monitor.providers.hubeau.api.asyncio.sleep",
        fake_sleep,
    )
    session = _FakeSession(_status_error(503), _status_error(503), _data([]))
    client = HubeauClient(session)  # type: ignore[arg-type]

    await client.async_get_stations_in_radius(0, 0, 1)

    assert waits == [2.0, 4.0]


@pytest.mark.asyncio
async def test_a_web_page_instead_of_data_is_retried_then_reported() -> None:
    """Test a body that is not JSON (as on 2026-11-18) is retried, then explained."""
    client, session = _client(
        *(_FakeResponse(ValueError("<html>")) for _ in range(3))
    )

    with pytest.raises(HubeauResponseError, match="web page instead of data"):
        await client.async_get_stations_in_radius(0, 0, 1)

    assert len(session.calls) == 3


@pytest.mark.asyncio
async def test_a_single_web_page_is_survived() -> None:
    """Test one odd answer does not take an update down."""
    client, session = _client(
        _FakeResponse(ValueError("<html>")), _data([{"code_station": "A"}])
    )

    assert await client.async_get_stations_in_radius(0, 0, 1)
    assert len(session.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [[], "text", None, {}, {"data": "x"}])
async def test_a_response_without_a_data_list_is_rejected(payload: object) -> None:
    """Test a changed response shape is reported."""
    client, _ = _client(payload)

    with pytest.raises(HubeauResponseError):
        await client.async_get_stations_in_radius(0, 0, 1)


@pytest.mark.asyncio
async def test_rows_that_are_not_objects_are_dropped() -> None:
    """Test a stray entry does not take the listing down."""
    client, _ = _client(_data([{"code_station": "A"}, "x", None, 3]))

    assert await client.async_get_stations_in_radius(0, 0, 1) == [{"code_station": "A"}]


# --- recent observations (value and 1-hour trend) ---------------------------------


@pytest.mark.asyncio
async def test_recent_observations_ask_for_the_last_hours_at_the_stations_pace() -> None:
    """Test no hourly thinning: the newest row is the value, the rest the trend."""
    rows = [
        {"date_obs": "2026-11-22T10:20:00Z", "resultat_obs": 2110},
        {"date_obs": "2026-11-22T10:10:00Z", "resultat_obs": 2108},
    ]
    client, session = _client(_data(rows))

    assert await client.async_get_recent("A060005050", "H") == rows
    (call,) = session.calls
    assert call["url"] == f"{BASE}/observations_tr"
    params = call["params"]
    assert params["code_entite"] == "A060005050"
    assert params["grandeur_hydro"] == "H"
    assert params["sort"] == "desc"
    assert params["size"] == 200
    assert "timestep" not in params
    assert 5.9 <= (datetime.now(UTC) - _param_time(call, "date_debut_obs")).total_seconds() / 3600 <= 6.1
    assert "libelle_qualification_obs" in params["fields"]


@pytest.mark.asyncio
async def test_a_station_silent_for_hours_is_asked_for_its_newest_observation() -> None:
    """Test no rows in the last hours: the last known value is still returned."""
    newest = {"date_obs": "2026-11-20T08:00:00Z", "resultat_obs": 2000}
    client, session = _client(_data([]), _data([newest]))

    assert await client.async_get_recent("A060005050", "H") == [newest]
    assert "date_debut_obs" not in session.calls[1]["params"]
    assert session.calls[1]["params"]["size"] == 1


@pytest.mark.asyncio
async def test_a_station_without_any_observation_gives_nothing() -> None:
    client, _session = _client(_data([]), _data([]))

    assert await client.async_get_recent("A060005050", "H") == []


# --- Vigicrues fallback -----------------------------------------------------------


def _vigicrues(points: list, **extra: object) -> dict:
    return {"Serie": {"CdStationHydro": "A061005051", "ObssHydro": points, **extra}}


def _epoch_ms(minutes_ago: float) -> int:
    return int((datetime.now(UTC) - timedelta(minutes=minutes_ago)).timestamp() * 1000)


@pytest.mark.asyncio
async def test_vigicrues_rows_come_back_in_hubeau_shape_and_units() -> None:
    """Test metres become millimetres, m³/s litres per second, newest first."""
    client, session = _client(
        _vigicrues([[_epoch_ms(60), 1.15], [_epoch_ms(10), 1.18], [_epoch_ms(30), 1.17]])
    )

    rows = await client.async_get_vigicrues_recent("A061005051", "H")

    assert [row["resultat_obs"] for row in rows] == [1180.0, 1170.0, 1150.0]
    assert all(row["date_obs"].endswith("Z") for row in rows)
    assert rows[0]["date_obs"] > rows[1]["date_obs"] > rows[2]["date_obs"]
    assert all(row["libelle_qualification_obs"] is None for row in rows)
    (call,) = session.calls
    assert call["url"] == "https://www.vigicrues.gouv.fr/services/observations.json/index.php"
    assert call["params"] == {
        "CdStationHydro": "A061005051",
        "GrdSerie": "H",
        "FormatSortie": "simple",
    }


@pytest.mark.asyncio
async def test_vigicrues_floating_point_noise_is_rounded_away() -> None:
    client, _ = _client(_vigicrues([[_epoch_ms(10), 1.18]]))

    (row,) = await client.async_get_vigicrues_recent("A061005051", "H")

    assert row["resultat_obs"] == 1180.0


@pytest.mark.asyncio
async def test_vigicrues_rows_older_than_the_recent_window_and_bad_points_are_dropped() -> None:
    client, _ = _client(
        _vigicrues(
            [
                [_epoch_ms(60 * 24), 1.0],  # a day old
                [_epoch_ms(10), None],  # no value
                [_epoch_ms(11), True],
                [_epoch_ms(12), "x"],
                ["x", 1.0],
                [_epoch_ms(13)],  # not a pair
                "junk",
                [_epoch_ms(14), 1.2],
            ]
        )
    )

    rows = await client.async_get_vigicrues_recent("A061005051", "H")

    assert [row["resultat_obs"] for row in rows] == [1200.0]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [{}, [], "x", {"Serie": None}, {"Serie": {}}, {"Serie": {"ObssHydro": "x"}}])
async def test_vigicrues_answer_without_a_series_is_a_response_error(payload: object) -> None:
    client, _ = _client(payload)

    with pytest.raises(HubeauResponseError, match="Vigicrues"):
        await client.async_get_vigicrues_recent("A061005051", "H")


@pytest.mark.asyncio
async def test_vigicrues_is_retried_like_hubeau() -> None:
    client, session = _client(TimeoutError(), _vigicrues([[_epoch_ms(5), 1.0]]))

    assert await client.async_get_vigicrues_recent("A061005051", "H")
    assert len(session.calls) == 2
