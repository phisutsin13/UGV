import asyncio

import httpx
import pytest
import respx

from ugv.sensors import (
    HttpSensorSource,
    SensorReading,
    SimSensorSource,
    is_fresh,
    parse_payload,
)
from ugv.sim import SimWorld


@pytest.mark.parametrize("bad", [0, 1.9, -5, 401, 9999, None, "abc", True, float("nan")])
def test_invalid_distance_becomes_none(bad):
    assert parse_payload({"distance_cm": bad, "pir": 0}, 0).distance_cm is None


def test_parses_valid():
    r = parse_payload({"distance_cm": 42.5, "pir": 1}, 7.0)
    assert (r.distance_cm, r.pir, r.at) == (42.5, True, 7.0)


@pytest.mark.parametrize("v,exp", [(0, False), (1, True), (True, True), (False, False), ("x", False), (None, False)])
def test_pir_parsing(v, exp):
    assert parse_payload({"distance_cm": 50, "pir": v}, 0).pir is exp


def test_missing_keys_ok():
    r = parse_payload({}, 1.0)
    assert r.distance_cm is None and r.pir is False


def test_is_fresh():
    r = SensorReading(50, False, 10.0)
    assert is_fresh(r, 10.9, 1.0) and not is_fresh(r, 11.1, 1.0) and not is_fresh(None, 0, 1.0)


@respx.mock
async def test_http_source_reads_values():
    respx.get("http://s/sensors").mock(return_value=httpx.Response(200, json={"distance_cm": 33.0, "pir": 1}))
    s = HttpSensorSource("http://s", 0.5)
    await s.poll_once()
    assert s.connected and s.latest.distance_cm == 33.0 and s.latest.pir is True


@respx.mock
async def test_http_source_offline_sets_disconnected():
    route = respx.get("http://s/sensors")
    route.mock(return_value=httpx.Response(200, json={"distance_cm": 33.0, "pir": 0}))
    s = HttpSensorSource("http://s", 0.5)
    await s.poll_once()
    first = s.latest
    route.mock(side_effect=httpx.ConnectError("down"))
    await s.poll_once()
    assert s.connected is False and s.latest is first


@respx.mock
async def test_http_source_bad_json_does_not_kill_loop():
    respx.get("http://s/sensors").mock(return_value=httpx.Response(200, text="not json"))
    s = HttpSensorSource("http://s", 0.5, period_s=0.01)
    task = asyncio.create_task(s.run())
    await asyncio.sleep(0.05)
    assert not task.done() and s.connected is False
    task.cancel()


async def test_no_url_means_disconnected():
    s = HttpSensorSource("", 0.5)
    await s.poll_once()
    assert s.connected is False and s.latest is None


async def test_sim_source_produces_readings():
    w = SimWorld()
    s = SimSensorSource(w, period_s=0.01)
    task = asyncio.create_task(s.run())
    await asyncio.sleep(0.1)
    task.cancel()
    assert s.connected and s.latest.distance_cm is not None
