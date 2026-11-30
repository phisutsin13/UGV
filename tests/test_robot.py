import asyncio
import time

import pytest

from ugv.autopilot import AutoParams, AutoState, Phase, decide
from ugv.config import Settings
from ugv.robot import RobotService
from ugv.sensors import SensorReading
from ugv.sim import SimWorld


@pytest.fixture
async def robot():
    s = Settings(_env_file=None, simulation=True, heartbeat_s=0.05, camera_source="sim", data_dir="/tmp/ugv-test-data")
    r = RobotService(s)
    await r.start()
    yield r
    await r.stop()


async def test_snapshot_shape(robot):
    await asyncio.sleep(0.3)
    snap = robot.snapshot()
    assert set(snap) >= {"mode", "estop", "simulation", "auto", "ugv", "sensor", "camera", "vehicle"}
    assert set(snap["auto"]) == {"phase", "reason"}
    assert set(snap["ugv"]) >= {"connected", "ip", "left", "right"}
    assert set(snap["sensor"]) == {"connected", "distance_cm", "pir", "age_s"}
    assert set(snap["camera"]) == {"connected", "source"}
    assert snap["mode"] == "manual" and snap["simulation"] is True and snap["estop"] is False
    assert snap["sensor"]["connected"] and snap["ugv"]["connected"]


async def test_vehicle_status_fake_in_simulation(robot):
    await asyncio.sleep(1.3)
    v = robot.snapshot()["vehicle"]
    assert v["available"] is True and v["battery_v"] is not None


async def test_auto_drives_forward_in_sim(robot):
    robot.set_mode("auto")
    await asyncio.sleep(0.6)
    assert robot.snapshot()["ugv"]["left"] > 0


async def test_estop_latches_and_reset_goes_manual(robot):
    robot.set_mode("auto")
    await asyncio.sleep(0.4)
    robot.estop()
    with pytest.raises(ValueError):
        robot.set_mode("auto")
    await asyncio.sleep(0.3)
    snap = robot.snapshot()
    assert snap["ugv"]["left"] == 0 and snap["ugv"]["right"] == 0 and snap["estop"] is True
    robot.reset_estop()
    snap = robot.snapshot()
    assert snap["mode"] == "manual" and snap["estop"] is False
    await asyncio.sleep(0.3)
    assert robot.snapshot()["ugv"]["left"] == 0  # ออโต้ไม่กลับมาวิ่งเอง


async def test_manual_ignored_in_auto(robot):
    robot.set_mode("auto")
    robot.manual_drive(-0.3, -0.3)
    await asyncio.sleep(0.4)
    assert robot.snapshot()["ugv"]["left"] > 0


async def test_manual_drive_works_and_expires(robot):
    robot.manual_drive(0.2, 0.2)
    await asyncio.sleep(0.2)
    assert robot.snapshot()["ugv"]["left"] == pytest.approx(0.2)
    await asyncio.sleep(1.3)
    assert robot.snapshot()["ugv"]["left"] == 0


async def test_switch_to_manual_stops_auto(robot):
    robot.set_mode("auto")
    await asyncio.sleep(0.4)
    robot.set_mode("manual")
    await asyncio.sleep(0.3)
    assert robot.snapshot()["ugv"]["left"] == 0


async def test_auto_stops_when_sensor_offline(robot):
    robot.set_mode("auto")
    await asyncio.sleep(0.4)
    robot._tasks["sensors"].cancel()
    robot.sensors.latest = SensorReading(100.0, False, time.monotonic() - 5)
    robot.sensors.connected = False
    await asyncio.sleep(0.6)
    snap = robot.snapshot()
    assert snap["auto"]["phase"] == "HALT" and snap["ugv"]["left"] == 0
    assert snap["sensor"]["connected"] is False


def test_autopilot_in_sim_world_never_gets_stuck():
    """จำลอง 5 นาทีเร็วๆ: BACKUP/TURN ไม่ค้างนาน และรถได้วิ่งจริง"""
    p = AutoParams()
    for seed in (1, 2, 3):
        w = SimWorld()
        w.seed(seed)
        st, stuck, max_stuck, moving = AutoState(), 0, 0, 0
        for i in range(3000):
            now = i * 0.1
            l, r, st, _ = decide(st, SensorReading(w.distance_cm, w.pir, now), now, p)
            w.left, w.right = l, r
            w.step(0.1)
            if st.phase in (Phase.BACKUP, Phase.TURN):
                stuck += 1
                max_stuck = max(max_stuck, stuck)
            else:
                stuck = 0
            moving += st.phase in (Phase.CRUISE, Phase.SLOW)
        assert max_stuck < 100, f"seed {seed}: ค้างโหมดหลบ {max_stuck} รอบ"
        assert moving > 1000, f"seed {seed}: วิ่งจริงน้อยไป {moving}"
