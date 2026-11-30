import httpx
import pytest
import respx

from ugv.sim import SimWorld
from ugv.ugv_client import HttpUgvClient, SimUgvClient, parse_status


@respx.mock
async def test_builds_waveshare_url():
    route = respx.get("http://10.0.0.5/js").mock(return_value=httpx.Response(200))
    c = HttpUgvClient("10.0.0.5", 0.5)
    assert await c.send_speed(0.2, -0.2) is True
    assert route.calls[0].request.url.params["json"] == '{"T":1,"L":0.2,"R":-0.2}'


@respx.mock
async def test_unreachable_returns_false():
    respx.get("http://10.0.0.5/js").mock(side_effect=httpx.ConnectTimeout("x"))
    assert await HttpUgvClient("10.0.0.5", 0.5).send_speed(0, 0) is False


@respx.mock
async def test_non_200_returns_false():
    respx.get("http://10.0.0.5/js").mock(return_value=httpx.Response(500))
    assert await HttpUgvClient("10.0.0.5", 0.5).send_speed(0, 0) is False


async def test_sim_client_moves_world():
    w = SimWorld()
    w.seed(1)
    w.distance_cm = 100
    await SimUgvClient(w).send_speed(0.2, 0.2)
    w.step(1.0)
    assert w.distance_cm == pytest.approx(80)


def test_sim_stops_at_collision_distance():
    w = SimWorld()
    w.seed(1)
    w.distance_cm = 16
    w.left = w.right = 0.3
    w.step(1.0)
    assert w.distance_cm == pytest.approx(15)


def test_sim_turn_rerolls_distance_in_range():
    w = SimWorld()
    w.seed(2)
    w.distance_cm = 15
    w.left, w.right = 0.2, -0.2
    for _ in range(10):
        w.step(0.1)
    assert 30 <= w.distance_cm <= 300


def test_sim_pir_toggles_over_time():
    w = SimWorld()
    w.seed(3)
    seen = set()
    for _ in range(400):
        w.step(0.1)
        seen.add(w.pir)
    assert seen == {True, False}


@respx.mock
async def test_status_query_is_read_only_t130():
    route = respx.get("http://10.0.0.5/js").mock(
        return_value=httpx.Response(200, json={"T": 1001, "v": 1109, "r": 1.5, "p": -2.0})
    )
    st = await HttpUgvClient("10.0.0.5", 0.5).get_status()
    assert route.calls[0].request.url.params["json"] == '{"T":130}'
    assert st == {"battery_v": 11.09, "roll": 1.5, "pitch": -2.0}


@respx.mock
async def test_status_none_when_car_silent_or_garbage():
    respx.get("http://10.0.0.5/js").mock(return_value=httpx.Response(200, text="ok"))
    assert await HttpUgvClient("10.0.0.5", 0.5).get_status() is None


def test_parse_status_unknown_keys_gives_none_fields():
    assert parse_status({"T": 5}) == {"battery_v": None, "roll": None, "pitch": None}
    assert parse_status("x") is None


async def test_sim_status_has_fake_values():
    st = await SimUgvClient(SimWorld()).get_status()
    assert st["battery_v"] and "roll" in st
