"""RobotService: รวมรถ เซ็นเซอร์ กล้อง โหมด และลูปออโต้ไว้ที่เดียว"""
import asyncio
import json
import re
import time
from pathlib import Path
from typing import Awaitable, Callable, Literal

from ugv.autopilot import AutoParams, AutoState, Phase, decide
from ugv.camera import CameraStream
from ugv.config import Settings
from ugv.discovery import find_sensor, find_ugv, local_subnet
from ugv.drive import DriveController
from ugv.sensors import HttpSensorSource, SensorSource, SimSensorSource, is_fresh
from ugv.sim import SimWorld
from ugv.ugv_client import HttpUgvClient, SimUgvClient

Mode = Literal["manual", "auto"]
_HOST = r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?"
_HOST_RE = re.compile(rf"^{_HOST}$")
_URL_RE = re.compile(rf"^http://{_HOST}$")
SPEED_LEVELS = {"slow": 0.35, "middle": 0.65, "fast": 1.0}
PAN_RANGE = (-180, 180)
TILT_RANGE = (-30, 90)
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

    async def send_raw(self, payload: dict) -> dict | None:
        return await self._inner.send_raw(payload) if self._inner else None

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
            self._learned = self._load_ips()
            self.client = DynamicUgvClient(settings.ugv_ip or self._learned.get("ugv_ip", ""), settings.http_timeout_s)
            self.sensors = HttpSensorSource(
                settings.sensor_url or self._learned.get("sensor_url", ""), settings.http_timeout_s, clock=clock
            )
        self.drive = DriveController(
            self.client, settings.max_speed, settings.heartbeat_s, settings.manual_timeout_s, clock=clock
        )
        self.camera = CameraStream(settings.camera_source)
        ms = settings.max_speed
        self.params = AutoParams(
            cruise=min(0.25, ms), slow=min(0.12, ms), turn=min(0.2, ms), stale_s=settings.sensor_stale_s
        )
        self.mode: Mode = "manual"
        self.speed_level = "fast"
        self.lights = {"io4": False, "io5": False}
        self.gimbal = {"pan": 0, "tilt": 0, "steady": False}
        self.last_reply: dict | None = None
        self._auto_state = AutoState()
        self._auto_reason = "โหมดมือ"
        self.vehicle: dict | None = None
        self._tasks: dict[str, asyncio.Task] = {}
        # ค้นหาอุปกรณ์อัตโนมัติ: IP ใน .env = ปักหมุดถาวร, IP ที่กรอกบนเว็บ = ปักจนกว่าจะกด "ค้นหา"
        self._env_pinned = {"ugv": bool(settings.ugv_ip), "sensor": bool(settings.sensor_url)}
        self._manual_pinned = {"ugv": False, "sensor": False}
        self._scan_requested = False
        self.scanning = False
        self.down_before_scan_s = 5.0
        self._last_scan = {"ugv": float("-inf"), "sensor": float("-inf")}
        self._down_since: dict[str, float | None] = {"ugv": None, "sensor": None}

    # ---------- IP ที่จำไว้ / ตั้งเอง ----------
    @property
    def _ips_file(self) -> Path:
        return Path(self.settings.data_dir) / "last_ips.json"

    def _load_ips(self) -> dict:
        try:
            data = json.loads(self._ips_file.read_text())
            return {k: v for k, v in data.items() if k in ("ugv_ip", "sensor_url") and isinstance(v, str)}
        except Exception:
            return {}

    def _save_ips(self) -> None:
        try:
            self._ips_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._ips_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._learned))
            tmp.replace(self._ips_file)
        except Exception:
            pass  # บันทึกไม่ได้ก็ไม่เป็นไร แค่ครั้งหน้าต้องค้นหาใหม่

    def set_devices(self, ugv_ip: str | None = None, sensor_url: str | None = None) -> None:
        if self.settings.simulation:
            raise ValueError("โหมดจำลองไม่ใช้อุปกรณ์จริง")
        new_ugv = new_sensor = None
        if ugv_ip is not None:
            v = ugv_ip.strip().removeprefix("http://").rstrip("/")
            if v and not _HOST_RE.match(v):
                raise ValueError("IP รถไม่ถูกต้อง")
            new_ugv = v
        if sensor_url is not None:
            v = sensor_url.strip().rstrip("/")
            if v and not v.startswith("http://"):
                v = "http://" + v
            if v and not _URL_RE.match(v):
                raise ValueError("ที่อยู่เซ็นเซอร์ไม่ถูกต้อง")
            new_sensor = v
        if new_ugv is not None:
            self._manual_pinned["ugv"] = bool(new_ugv)
            if new_ugv:
                self.client.set_ip(new_ugv)
                self._learned["ugv_ip"] = new_ugv
        if new_sensor is not None:
            self._manual_pinned["sensor"] = bool(new_sensor)
            if new_sensor:
                self.sensors.set_url(new_sensor)
                self._learned["sensor_url"] = new_sensor
        self._save_ips()

    def request_scan(self) -> None:
        if self.settings.simulation:
            raise ValueError("โหมดจำลองไม่ใช้อุปกรณ์จริง")
        self._manual_pinned = {"ugv": False, "sensor": False}
        self._scan_requested = True

    # ---------- วงจรชีวิต ----------
    async def start(self) -> None:
        self.camera.start()
        self._tasks["drive"] = asyncio.create_task(self.drive.run(), name="drive")
        self._tasks["sensors"] = asyncio.create_task(self.sensors.run(), name="sensors")
        self._tasks["auto"] = asyncio.create_task(self._auto_loop(), name="auto")
        self._tasks["status"] = asyncio.create_task(self._status_loop(), name="vehicle-status")
        if not self.settings.simulation:
            self._tasks["discovery"] = asyncio.create_task(self._discovery_loop(), name="discovery")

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

    async def _discovery_loop(self) -> None:
        tick = min(1.0, self.settings.scan_interval_s)
        while True:
            await asyncio.sleep(tick)
            try:
                await self._discovery_step()
            except Exception:
                self.scanning = False

    async def _discovery_step(self) -> None:
        now = self._clock()
        connected = {"ugv": self.drive.connected, "sensor": bool(self.sensors.connected)}
        known = {"ugv": bool(self.client.ip), "sensor": bool(self.sensors.url)}
        force = self._scan_requested
        need: list[str] = []
        for name in ("ugv", "sensor"):
            if connected[name]:
                self._down_since[name] = None
            elif self._down_since[name] is None:
                self._down_since[name] = now
            if self._env_pinned[name] or self._manual_pinned[name]:
                continue  # request_scan() ล้างการปักหมุดที่กรอกเองไปแล้ว
            down_for = 0.0 if self._down_since[name] is None else now - self._down_since[name]
            due = (not known[name]) or down_for >= self.down_before_scan_s
            if force or (due and now - self._last_scan[name] >= self.settings.scan_interval_s):
                need.append(name)
        if not need:
            return
        self._scan_requested = False
        self.scanning = True
        try:
            net = local_subnet()
            for name in need:
                self._last_scan[name] = self._clock()
                if name == "ugv":
                    ip = await find_ugv(net, self.settings.http_timeout_s)
                    if ip:
                        if ip != self.client.ip:
                            self.client.set_ip(ip)
                        self._learned["ugv_ip"] = ip
                else:
                    url = await find_sensor(net, self.settings.http_timeout_s)
                    if url:
                        if url != self.sensors.url:
                            self.sensors.set_url(url)
                        self._learned["sensor_url"] = url
            self._save_ips()
        finally:
            self.scanning = False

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
            cap = self.settings.max_speed * SPEED_LEVELS[self.speed_level]  # ระดับความเร็ว = เพดานความเร็วมือ
            clip = lambda v: max(-cap, min(cap, v))
            self.drive.set_manual(clip(left), clip(right))

    def set_speed(self, level: str) -> None:
        if level not in SPEED_LEVELS:
            raise ValueError("ระดับความเร็วไม่ถูกต้อง")
        self.speed_level = level

    async def send_raw(self, payload: dict) -> dict | None:
        """ส่งคำสั่งดิบถึงรถ (หยุดฉุกเฉินอยู่ = ไม่ส่ง) และเก็บคำตอบล่าสุดไว้โชว์ในหน้าเว็บ"""
        if self.drive.estopped:
            raise ValueError("หยุดฉุกเฉินอยู่ ต้องรีเซ็ตก่อน")
        reply = await self.client.send_raw(payload)
        self.last_reply = {"cmd": payload, "reply": reply, "ok": reply is not None}
        return reply

    async def set_lights(self, io4: bool | None = None, io5: bool | None = None) -> bool:
        new = {"io4": self.lights["io4"] if io4 is None else io4, "io5": self.lights["io5"] if io5 is None else io5}
        ok = await self.send_raw({"T": 132, "IO4": 255 if new["io4"] else 0, "IO5": 255 if new["io5"] else 0}) is not None
        if ok:
            self.lights = new
        return ok

    async def set_gimbal(self, pan: float, tilt: float) -> bool:
        pan = int(max(PAN_RANGE[0], min(PAN_RANGE[1], pan)))
        tilt = int(max(TILT_RANGE[0], min(TILT_RANGE[1], tilt)))
        ok = await self.send_raw({"T": 133, "X": pan, "Y": tilt, "SPD": 0, "ACC": 0}) is not None
        if ok:
            self.gimbal.update(pan=pan, tilt=tilt)
        return ok

    async def set_steady(self, on: bool) -> bool:
        ok = await self.send_raw({"T": 137, "s": 1 if on else 0, "y": 0}) is not None
        if ok:
            self.gimbal["steady"] = on
        return ok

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
            "devices": {
                "ugv_ip": ip,
                "sensor_url": "sim" if self.settings.simulation else self.sensors.url,
                "scanning": self.scanning,
                "auto": {
                    n: (not self.settings.simulation) and not (self._env_pinned[n] or self._manual_pinned[n])
                    for n in ("ugv", "sensor")
                },
            },
            "speed": self.speed_level,
            "lights": self.lights,
            "gimbal": self.gimbal,
            "last_reply": self.last_reply,
            "vehicle": {
                "available": v is not None,
                "battery_v": v["battery_v"] if v else None,
                "roll": v["roll"] if v else None,
                "pitch": v["pitch"] if v else None,
            },
        }
