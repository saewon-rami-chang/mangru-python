"""Unit tests for the Mangru Python client.

Uses ``responses`` to mock the HTTP layer so we don't hit the real API.
Tests focus on:

* Correct request construction (URL, query params, auth header)
* DataFrame shape for readings (wide vs long)
* Optional geo wrapping
* Pagination via cursors
* Error code → exception mapping
* CSV-style parameter coercion (bbox tuple, networks list)
"""

from __future__ import annotations

import json

import pandas as pd
import pytest
import responses

from mangru import (
    AuthError,
    Client,
    InvalidRequestError,
    MangruError,
    NotFoundError,
    RateLimitError,
)


BASE = "https://api.mangru.live"


# ── Fixtures and helpers ──────────────────────────────────────────────


def _ok(meta: dict | None = None, data=None) -> dict:
    """Build a successful API envelope."""
    return {
        "meta": {"version": "2.0", "request_id": "req_test", **(meta or {})},
        "data": data,
    }


def _err(code: str, message: str = "boom") -> dict:
    return {
        "meta": {"version": "2.0", "request_id": "req_test"},
        "error": {"code": code, "message": message},
    }


SAMPLE_READINGS = [
    {
        "id": "RKSI", "network": "metar",
        "lat": 37.469, "lng": 126.450, "ts": 1779152400, "country": "KR",
        "values": {"air_temp": 23.0, "wind_speed": 2.57},
    },
    {
        "id": "RKSS", "network": "metar",
        "lat": 37.558, "lng": 126.794, "ts": 1779152400, "country": "KR",
        "values": {"air_temp": 22.5, "wind_speed": 3.1, "pressure": 1013.2},
    },
]


@pytest.fixture
def client():
    return Client(api_key="msk_test_xxx")


# ── Request construction ──────────────────────────────────────────────


@responses.activate
def test_readings_sends_auth_header(client):
    responses.get(
        f"{BASE}/v2/readings",
        json=_ok(data=SAMPLE_READINGS),
    )
    client.readings(network="metar")
    assert responses.calls[0].request.headers["Authorization"] == "Bearer msk_test_xxx"


@responses.activate
def test_readings_passes_filter_params(client):
    responses.get(
        f"{BASE}/v2/readings",
        json=_ok(data=SAMPLE_READINGS),
    )
    client.readings(
        network="metar",
        bbox=(126, 37, 128, 38),
        variables=["air_temp", "pm2_5"],
    )
    qs = responses.calls[0].request.url
    assert "network=metar" in qs
    assert "bbox=126%2C37%2C128%2C38" in qs   # URL-encoded comma
    assert "variables=air_temp%2Cpm2_5" in qs


@responses.activate
def test_readings_drops_none_params(client):
    """Params we didn't pass shouldn't appear in the URL."""
    responses.get(
        f"{BASE}/v2/readings",
        json=_ok(data=SAMPLE_READINGS),
    )
    client.readings(network="metar")
    qs = responses.calls[0].request.url
    assert "bbox" not in qs
    assert "variable=" not in qs
    assert "limit" not in qs


def test_bbox_validation():
    """Bad bbox should raise before any HTTP request."""
    m = Client(api_key="x")
    with pytest.raises(ValueError, match="bbox"):
        m.readings(bbox=(1, 2, 3))  # only 3 values


def test_center_validation():
    m = Client(api_key="x")
    with pytest.raises(ValueError, match="center"):
        m.readings(center=(1, 2, 3))


# ── DataFrame shape ───────────────────────────────────────────────────


@responses.activate
def test_readings_wide_format(client):
    responses.get(f"{BASE}/v2/readings", json=_ok(data=SAMPLE_READINGS))
    df = client.readings(network="metar")

    assert isinstance(df, pd.DataFrame)
    assert len(df) == 2
    # Variables become columns; missing values are NaN
    assert "air_temp" in df.columns
    assert "wind_speed" in df.columns
    assert "pressure" in df.columns
    assert df.loc[0, "air_temp"] == 23.0
    assert pd.isna(df.loc[0, "pressure"])   # first reading didn't include it
    # Meta columns are present
    assert {"id", "network", "lat", "lng", "ts", "country"}.issubset(df.columns)


@responses.activate
def test_readings_long_format(client):
    responses.get(f"{BASE}/v2/readings", json=_ok(data=SAMPLE_READINGS))
    df = client.readings(network="metar", format="long")

    # Two readings × (2 + 3) variables = 5 rows
    assert len(df) == 5
    assert set(df["variable"]) == {"air_temp", "wind_speed", "pressure"}
    assert "value" in df.columns


@responses.activate
def test_readings_empty(client):
    responses.get(f"{BASE}/v2/readings", json=_ok(data=[]))
    df = client.readings()
    assert isinstance(df, pd.DataFrame)
    assert len(df) == 0
    # Empty frame still has the meta columns
    assert {"id", "network", "lat", "lng", "ts", "country"}.issubset(df.columns)


def test_invalid_format_raises():
    m = Client(api_key="x")
    with pytest.raises(ValueError, match="format"):
        m.readings(format="square")


# ── Pagination ────────────────────────────────────────────────────────


@responses.activate
def test_readings_auto_paginates(client):
    """Two-page response should be concatenated."""
    page1 = _ok(meta={"next_cursor": "abc"}, data=SAMPLE_READINGS)
    page2 = _ok(meta={"next_cursor": None}, data=SAMPLE_READINGS)
    responses.get(f"{BASE}/v2/readings", json=page1)
    responses.get(f"{BASE}/v2/readings", json=page2)

    df = client.readings(network="metar")
    assert len(df) == 4  # 2 + 2

    # Second call should include the cursor parameter
    assert "cursor=abc" in responses.calls[1].request.url


@responses.activate
def test_readings_no_paginate_returns_first_page_only(client):
    page1 = _ok(meta={"next_cursor": "abc"}, data=SAMPLE_READINGS)
    responses.get(f"{BASE}/v2/readings", json=page1)
    df = client.readings(network="metar", paginate=False)
    assert len(df) == 2
    assert len(responses.calls) == 1


# ── Error handling ────────────────────────────────────────────────────


@responses.activate
def test_unauthorized_raises_autherror(client):
    responses.get(
        f"{BASE}/v2/readings",
        json=_err("unauthorized", "missing API key"),
        status=401,
    )
    with pytest.raises(AuthError) as exc_info:
        client.readings()
    assert exc_info.value.code == "unauthorized"
    assert exc_info.value.status_code == 401
    assert exc_info.value.request_id == "req_test"


@responses.activate
def test_invalid_bbox_raises_invalidrequest(client):
    responses.get(
        f"{BASE}/v2/readings",
        json=_err("invalid_bbox", "bbox must have 4 numbers"),
        status=400,
    )
    with pytest.raises(InvalidRequestError) as exc_info:
        client.readings()
    assert exc_info.value.code == "invalid_bbox"


@responses.activate
def test_rate_limited(client):
    responses.get(
        f"{BASE}/v2/readings",
        json=_err("rate_limited", "quota exceeded"),
        status=429,
    )
    with pytest.raises(RateLimitError):
        client.readings()


@responses.activate
def test_404_raises_notfound(client):
    responses.get(
        f"{BASE}/v2/nope",
        json=_err("not_found", "no such endpoint"),
        status=404,
    )
    with pytest.raises(NotFoundError):
        client._transport.get("/v2/nope")


@responses.activate
def test_unknown_error_code_falls_back_to_base(client):
    """An error code we don't know about should still raise MangruError."""
    responses.get(
        f"{BASE}/v2/readings",
        json=_err("totally_made_up_code", "huh"),
        status=400,
    )
    with pytest.raises(MangruError) as exc_info:
        client.readings()
    assert exc_info.value.code == "totally_made_up_code"


# ── History ───────────────────────────────────────────────────────────


@responses.activate
def test_history_wide(client):
    history_payload = {
        "station": {"id": "108", "network": "aws"},
        "readings": [
            {"ts": 1779152400, "values": {"air_temp": 20.1, "humidity": 65}},
            {"ts": 1779156000, "values": {"air_temp": 20.5, "humidity": 63}},
        ],
    }
    responses.get(f"{BASE}/v2/history", json=_ok(data=history_payload))
    df = client.history(network="aws", station="108")
    assert len(df) == 2
    assert "air_temp" in df.columns
    assert df.loc[0, "air_temp"] == 20.1


# ── Reference data ────────────────────────────────────────────────────


@responses.activate
def test_networks(client):
    responses.get(
        f"{BASE}/v2/networks",
        json=_ok(data=[
            {"key": "metar", "name": "METAR", "network_type": "wmo"},
            {"key": "aws",   "name": "KMA AWS", "network_type": "national_dense"},
        ]),
    )
    df = client.networks()
    assert len(df) == 2
    assert list(df["key"]) == ["metar", "aws"]


@responses.activate
def test_variables(client):
    responses.get(
        f"{BASE}/v2/variables",
        json=_ok(data={
            "variables": [
                {"key": "air_temp", "name": "Temperature", "unit": "°C"},
            ],
            "categories": [{"key": "weather", "name": "Weather"}],
        }),
    )
    df = client.variables()
    assert len(df) == 1
    assert df.loc[0, "unit"] == "°C"


# ── Status (no auth) ──────────────────────────────────────────────────


@responses.activate
def test_status_no_auth():
    """Status should work even without an API key set."""
    m = Client(api_key=None)
    responses.get(
        f"{BASE}/v2/status",
        json=_ok(data=[{"network": "metar", "ts": 1779152400, "count": 10251}]),
    )
    df = m.status()
    # Request should NOT have an Authorization header
    assert "Authorization" not in responses.calls[0].request.headers
    assert len(df) == 1