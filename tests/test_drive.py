import asyncio
import math

from ugv.drive import DriveController


class FakeClient:
    def __init__(self):
        self.calls = []
        self.ok = True

    async def send_speed(self, left, right):
        self.calls.append((left, right))
        return self.ok

    async def get_status(self):
        return None


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make(max_speed=0.3, heartbeat_s=0.5, timeout=1.0):
    fake, clock = FakeClient(), Clock()
    d = DriveController(fake, max_speed, heartbeat_s, timeout, clock=clock)
    return d, fake, clock


async def test_clamps_to_max_speed():
    d, fake, _ = make(max_speed=0.3)
    d.set_manual(1.0, -1.0)
    await d.tick()
    assert fake.calls[-1] == (0.3, -0.3)


async def test_manual_command_expires():
    d, fake, clock = make()
    d.set_manual(0.2, 0.2)
    await d.tick()
    assert fake.calls[-1] == (0.2, 0.2)
    clock.t += 1.1
    await d.tick()
    assert fake.calls[-1] == (0, 0)


async def test_auto_command_does_not_expire():
    d, fake, clock = make()
    d.set_auto(0.2, 0.2)
    clock.t += 10
    await d.tick()
    assert fake.calls[-1] == (0.2, 0.2)


async def test_estop_overrides_and_latches():
    d, fake, _ = make()
    d.set_auto(0.2, 0.2)
    d.estop()
    d.set_manual(0.2, 0.2)
    await d.tick()
    assert fake.calls[-1] == (0, 0) and d.estopped
    d.reset_estop()
    await d.tick()
    assert fake.calls[-1] == (0, 0)  # ไม่คืนคำสั่งเก่า
    assert not d.estopped


async def test_connection_status_tracks_failures():
    d, fake, _ = make()
    fake.ok = False
    for _ in range(2):
        await d.tick()
    assert d.connected is False
    await d.tick()
    assert d.connected is False
    fake.ok = True
    await d.tick()
    assert d.connected is True


async def test_nan_is_treated_as_stop():
    d, fake, _ = make()
    d.set_manual(math.nan, 0.2)
    await d.tick()
    assert fake.calls[-1] == (0, 0.2)


async def test_heartbeat_resends_within_limit():
    d, fake, _ = make(heartbeat_s=0.05)
    d.set_auto(0.2, 0.2)
    task = asyncio.create_task(d.run())
    await asyncio.sleep(0.3)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert len([c for c in fake.calls if c == (0.2, 0.2)]) >= 5
    assert fake.calls[-1] == (0, 0)  # ตอนปิดส่งหยุด


async def test_connected_drops_only_after_three_failures():
    d, fake, _ = make()
    await d.tick()
    assert d.connected is True
    fake.ok = False
    await d.tick()
    await d.tick()
    assert d.connected is True
    await d.tick()
    assert d.connected is False


async def test_command_change_is_sent_immediately_not_at_next_heartbeat():
    d, fake, _ = make(heartbeat_s=5.0)  # heartbeat ช้ามาก
    task = asyncio.create_task(d.run())
    await asyncio.sleep(0.05)
    d.set_manual(0.2, 0.2)
    await asyncio.sleep(0.1)
    assert fake.calls[-1] == (0.2, 0.2)
    d.set_manual(0, 0)  # ปล่อยปุ่ม → ต้องหยุดทันที
    await asyncio.sleep(0.1)
    assert fake.calls[-1] == (0, 0)
    n = len(fake.calls)
    d.set_manual(0, 0)  # คำสั่งซ้ำไม่เปลี่ยนค่า → ไม่ยิงเพิ่ม
    await asyncio.sleep(0.1)
    assert len(fake.calls) == n
    d.set_auto(0.2, 0.2)
    d.estop()
    await asyncio.sleep(0.1)
    assert fake.calls[-1] == (0, 0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def test_manual_expiry_stops_near_timeout_not_next_heartbeat():
    """heartbeat ช้า (5 วิ) แต่คำสั่งมือหมดอายุ 0.3 วิ → ต้องส่งหยุดราว 0.3 วิ ไม่ใช่รอ 5 วิ"""
    fake, clock = FakeClient(), None
    d = DriveController(fake, 0.3, 5.0, 0.3)  # ใช้นาฬิกาจริง
    task = asyncio.create_task(d.run())
    await asyncio.sleep(0.05)
    d.set_manual(0.2, 0.2)
    await asyncio.sleep(0.15)
    assert fake.calls[-1] == (0.2, 0.2)
    await asyncio.sleep(0.4)  # รวม ~0.6 วิ เกินเวลาหมดอายุ แต่ไม่ถึง heartbeat
    assert fake.calls[-1] == (0, 0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def test_speeds_are_rounded_to_3_decimals():
    d, fake, _ = make(max_speed=0.5)
    d.set_auto(0.17857142857142858, -0.123456)
    await d.tick()
    assert fake.calls[-1] == (0.179, -0.123)
