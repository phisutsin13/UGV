import asyncio
import ipaddress
import json

import httpx
import pytest
import respx

from tests.conftest import make_settings
from ugv.discovery import find_sensor, find_ugv, local_subnet
from ugv.robot import RobotService

NET = ipaddress.ip_network("192.168.1.0/24")


def ugv_responder(ugv_ip, body=None):
    def handler(request: httpx.Request):
        if request.url.host == ugv_ip:
            return httpx.Response(200, json=body if body is not None else {"T": 1001, "v": 1110})
        raise httpx.ConnectTimeout("silent")

    return handler


@respx.mock
async def test_find_ugv_returns_responding_ip():
    route = respx.get(url__regex=r"http://192\.168\.1\.\d+/js.*").mock(side_effect=ugv_responder("192.168.1.20"))
    assert await find_ugv(NET, timeout_s=0.2) == "192.168.1.20"
    # ใช้คำสั่งอ่านอย่างเดียว T:130 เท่านั้น ไม่เคยส่งคำสั่งวิ่ง
    assert all(c.request.url.params["json"] == '{"T":130}' for c in route.calls)


@respx.mock
async def test_find_ugv_none_when_silent():
    respx.get(url__regex=r"http://192\.168\.1\.\d+/js.*").mock(side_effect=httpx.ConnectTimeout("x"))
    assert await find_ugv(NET, timeout_s=0.2) is None


@respx.mock
async def test_find_ugv_ignores_devices_that_are_not_the_car():
    def handler(request):
        if request.url.host == "192.168.1.5":
            return httpx.Response(200, text="<html>router</html>")
        if request.url.host == "192.168.1.6":
            return httpx.Response(200, json={"hello": 1})  # JSON แต่ไม่มีคีย์ T
        if request.url.host == "192.168.1.7":
            return httpx.Response(404)
        raise httpx.ConnectTimeout("x")

    respx.get(url__regex=r"http://192\.168\.1\.\d+/js.*").mock(side_effect=handler)
    assert await find_ugv(NET, timeout_s=0.2) is None


@respx.mock
async def test_find_sensor_prefers_mdns_name():
    respx.get("http://ugv-sensor.local/sensors").mock(return_value=httpx.Response(200, json={"distance_cm": 50, "pir": 0}))
    assert await find_sensor(NET, timeout_s=0.2) == "http://ugv-sensor.local"


@respx.mock
async def test_find_sensor_scans_when_mdns_fails():
    respx.get("http://ugv-sensor.local/sensors").mock(side_effect=httpx.ConnectError("no mdns"))

    def handler(request):
        if request.url.host == "192.168.1.60":
            return httpx.Response(200, json={"distance_cm": None, "pir": 1})
        raise httpx.ConnectTimeout("x")

    respx.get(url__regex=r"http://192\.168\.1\.\d+/sensors").mock(side_effect=handler)
    assert await find_sensor(NET, timeout_s=0.2) == "http://192.168.1.60"


def test_local_subnet_is_slash_24():
    n = local_subnet()
    assert isinstance(n, ipaddress.IPv4Network) and n.prefixlen == 24


# ---------- ผูกกับ RobotService ----------
def real_settings(tmp_path, **kw):
    return make_settings(tmp_path, simulation=False, scan_interval_s=0.05, **kw)


class Counter:
    def __init__(self, result):
        self.result, self.calls = result, 0

    async def __call__(self, *a, **k):
        self.calls += 1
        return self.result


async def run_robot(robot, secs):
    robot.down_before_scan_s = 0.0
    await robot.start()
    await asyncio.sleep(secs)
    await robot.stop()


async def test_env_ip_disables_scan(tmp_path, monkeypatch):
    u, s = Counter("10.0.0.99"), Counter("http://10.0.0.98")
    monkeypatch.setattr("ugv.robot.find_ugv", u)
    monkeypatch.setattr("ugv.robot.find_sensor", s)
    robot = RobotService(real_settings(tmp_path, ugv_ip="10.9.9.9", sensor_url="http://10.9.9.8"))
    await run_robot(robot, 0.4)
    assert u.calls == 0 and s.calls == 0
    assert robot.snapshot()["ugv"]["ip"] == "10.9.9.9"


async def test_empty_ip_scans_and_saves_last_ips(tmp_path, monkeypatch):
    monkeypatch.setattr("ugv.robot.find_ugv", Counter("10.0.0.7"))
    monkeypatch.setattr("ugv.robot.find_sensor", Counter("http://10.0.0.8"))
    robot = RobotService(real_settings(tmp_path))
    await run_robot(robot, 0.5)
    saved = json.loads((tmp_path / "last_ips.json").read_text())
    assert saved == {"ugv_ip": "10.0.0.7", "sensor_url": "http://10.0.0.8"}
    assert robot.snapshot()["ugv"]["ip"] == "10.0.0.7"


async def test_last_ips_reused_on_next_start(tmp_path, monkeypatch):
    (tmp_path / "last_ips.json").write_text(json.dumps({"ugv_ip": "10.0.0.7", "sensor_url": "http://10.0.0.8"}))
    robot = RobotService(real_settings(tmp_path))
    assert robot.snapshot()["ugv"]["ip"] == "10.0.0.7"  # ใช้ทันทีก่อนสแกน
    assert robot.sensors.url == "http://10.0.0.8"


async def test_env_beats_last_ips(tmp_path):
    (tmp_path / "last_ips.json").write_text(json.dumps({"ugv_ip": "10.0.0.7", "sensor_url": "http://10.0.0.8"}))
    robot = RobotService(real_settings(tmp_path, ugv_ip="10.1.1.1"))
    assert robot.snapshot()["ugv"]["ip"] == "10.1.1.1"
    assert robot.sensors.url == "http://10.0.0.8"


async def test_corrupt_last_ips_is_ignored(tmp_path):
    (tmp_path / "last_ips.json").write_text("{not json")
    robot = RobotService(real_settings(tmp_path))
    assert robot.snapshot()["ugv"]["ip"] == ""


async def test_manual_ip_stops_scanning_that_device_and_scan_button_resumes(tmp_path, monkeypatch):
    u = Counter("10.0.0.7")
    monkeypatch.setattr("ugv.robot.find_ugv", u)
    monkeypatch.setattr("ugv.robot.find_sensor", Counter(None))
    robot = RobotService(real_settings(tmp_path))
    robot.set_devices(ugv_ip="10.5.5.5")
    await run_robot(robot, 0.4)
    assert u.calls == 0 and robot.snapshot()["ugv"]["ip"] == "10.5.5.5"
    robot2 = RobotService(real_settings(tmp_path))
    robot2.set_devices(ugv_ip="10.5.5.5")
    robot2.request_scan()
    await run_robot(robot2, 0.4)
    assert u.calls >= 1


@pytest.mark.parametrize("bad", ["http://evil/../x", "a b", "1.2.3.4/path", "user@host", "", "x" * 300])
def test_set_devices_rejects_bad_hosts(tmp_path, bad):
    robot = RobotService(real_settings(tmp_path))
    if bad == "":
        robot.set_devices(ugv_ip="")  # ว่าง = กลับไปค้นหาเอง ใช้ได้
        return
    with pytest.raises(ValueError):
        robot.set_devices(ugv_ip=bad)


def test_set_devices_normalizes_sensor_url(tmp_path):
    robot = RobotService(real_settings(tmp_path))
    robot.set_devices(sensor_url=" 192.168.1.9/ ")
    assert robot.sensors.url == "http://192.168.1.9"
    robot.set_devices(sensor_url="http://ugv-sensor.local:8080/")
    assert robot.sensors.url == "http://ugv-sensor.local:8080"


def test_set_devices_rejected_in_simulation(tmp_path):
    robot = RobotService(make_settings(tmp_path))
    with pytest.raises(ValueError):
        robot.set_devices(ugv_ip="10.0.0.1")
