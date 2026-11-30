"""RobotService: รวมรถ เซ็นเซอร์ กล้อง โหมด และลูปออโต้ไว้ที่เดียว"""
import asyncio
import time
from typing import Awaitable, Callable, Literal

from ugv.autopilot import AutoParams, AutoState, Phase, decide
from ugv.camera import CameraStream
from ugv.config import Settings
from ugv.drive import DriveController
from ugv.sensors import HttpSensorSource, SensorSource, SimSensorSource, is_fresh
from ugv.sim import SimWorld
from ugv.ugv_client import HttpUgvClient, SimUgvClient

Mode = Literal["manual", "auto"]
AUTO_PERIOD_S = 0.1
STATUS_PERIOD_S = 1.0


class DynamicUgvClient:
    """ห่อ HttpUgvClient ให้เปลี่ยน IP ได้ขณะรัน (ฮอตสปอตเปลี่ยน IP บ่อย) ไม่มี IP = ส่งไม่สำเร็จ"""

    def __init__(self, ip: str, timeout_s: float) -> None:
        self._timeout_s = timeout_s
        self._inner: HttpUgvClient | None = None
        self._retired: list[HttpUgvClient] = []
        self.ip = ""
        self.set_ip(ip)

    def set_ip(self, ip: str) -> None:
        if self._inner is not None:
            self._retired.append(self._inner)  # ปิดตอน aclose (กันปิดระหว่างมีคำขอค้าง)
        self.ip = ip.strip()
        self._inner = HttpUgvClient(self.ip, self._timeout_s) if self.ip else None

    async def send_speed(self, left: float, right: float) -> bool:
        return await self._inner.send_speed(left, right) if self._inner else False

    async def get_status(self) -> dict | None:
        return await self._inner.get_status() if self._inner else None

    async def aclose(self) -> None:
        for c in [*self._retired, *([self._inner] if self._inner else [])]:
            await c.aclose()
        self._retired.clear()


class RobotService:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self._clock = clock
        self.world: SimWorld | None = None
        if settings.simulation:
            self.world = SimWorld()
            self.client = SimUgvClient(self.world)
            self.sensors: SensorSource = SimSensorSource(self.world, clock=clock)
        else:
            self.client = DynamicUgvClient(settings.ugv_ip, settings.http_timeout_s)
            self.sensors = HttpSensorSource(settings.sensor_url, settings.http_timeout_s, clock=clock)
        self.drive = DriveController(
            self.client, settings.max_speed, settings.heartbeat_s, settings.manual_timeout_s, clock=clock
        )
        self.camera = CameraStream(settings.camera_source)
        ms = settings.max_speed
        self.params = AutoParams(
            cruise=min(0.25, ms), slow=min(0.12, ms), turn=min(0.2, ms), stale_s=settings.sensor_stale_s
        )
        self.mode: Mode = "manual"
        self._auto_state = AutoState()
        self._auto_reason = "โหมดมือ"
        self.vehicle: dict | None = None
        self._tasks: dict[str, asyncio.Task] = {}

    # ---------- วงจรชีวิต ----------
    async def start(self) -> None:
        self.camera.start()
        self._tasks["drive"] = asyncio.create_task(self.drive.run(), name="drive")
        self._tasks["sensors"] = asyncio.create_task(self.sensors.run(), name="sensors")
        self._tasks["auto"] = asyncio.create_task(self._auto_loop(), name="auto")
        self._tasks["status"] = asyncio.create_task(self._status_loop(), name="vehicle-status")

    async def stop(self) -> None:
        self.camera.stop()
        for t in self._tasks.values():
            t.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        self._tasks.clear()
        aclose = getattr(self.client, "aclose", None)
        if aclose:
            await aclose()

    # ---------- ลูปพื้นหลัง ----------
    async def _auto_loop(self) -> None:
        while True:
            await asyncio.sleep(AUTO_PERIOD_S)
            try:
                if self.mode != "auto" or self.drive.estopped:
                    continue
                l, r, self._auto_state, self._auto_reason = decide(
                    self._auto_state, self.sensors.latest, self._clock(), self.params
                )
                self.drive.set_auto(l, r)
            except Exception:
                self.drive.set_auto(0.0, 0.0)  # ผิดพลาดตรงไหนก็หยุดไว้ก่อน

    async def _status_loop(self) -> None:
        while True:
            try:
                self.vehicle = await self.client.get_status()
            except Exception:
                self.vehicle = None
            await asyncio.sleep(STATUS_PERIOD_S)

    # ---------- คำสั่ง ----------
    def set_mode(self, mode: Mode) -> None:
        if mode not in ("manual", "auto"):
            raise ValueError("โหมดไม่ถูกต้อง")
        if mode == "auto":
            if self.drive.estopped:
                raise ValueError("หยุดฉุกเฉินอยู่ ต้องรีเซ็ตก่อน")
            self._auto_state = AutoState()
            self._auto_reason = "เริ่มออโต้"
        else:
            self.drive.set_auto(0.0, 0.0)
            self._auto_reason = "โหมดมือ"
        self.mode = mode

    def manual_drive(self, left: float, right: float) -> None:
        if self.mode == "manual":
            self.drive.set_manual(left, right)

    def estop(self) -> None:
        self.drive.estop()
        self.mode = "manual"
        self._auto_reason = "หยุดฉุกเฉิน"

    def reset_estop(self) -> None:
        self.drive.reset_estop()
        self.mode = "manual"
        self._auto_reason = "โหมดมือ"

    # ---------- สถานะ ----------
    def snapshot(self) -> dict:
        now = self._clock()
        latest = self.sensors.latest
        fresh = is_fresh(latest, now, self.settings.sensor_stale_s)
        if self.mode == "auto":
            phase = self._auto_state.phase.value
        else:
            phase = "IDLE"
        v = self.vehicle
        ip = "sim" if self.settings.simulation else getattr(self.client, "ip", "")
        return {
            "mode": self.mode,
            "estop": self.drive.estopped,
            "simulation": self.settings.simulation,
            "auto": {"phase": phase, "reason": self._auto_reason},
            "ugv": {
                "connected": self.drive.connected,
                "ip": ip,
                "left": self.drive.last_sent[0],
                "right": self.drive.last_sent[1],
            },
            "sensor": {
                "connected": bool(self.sensors.connected),
                "distance_cm": latest.distance_cm if (latest and fresh) else None,
                "pir": bool(latest.pir) if (latest and fresh) else False,
                "age_s": round(now - latest.at, 2) if latest else None,
            },
            "camera": {"connected": self.camera.connected, "source": self.settings.camera_source},
            "vehicle": {
                "available": v is not None,
                "battery_v": v["battery_v"] if v else None,
                "roll": v["roll"] if v else None,
                "pitch": v["pitch"] if v else None,
            },
        }
