"""ค่าเซ็นเซอร์จาก ESP32 ตัวที่สอง (HC-SR04 + PIR) หรือจากโลกจำลอง"""
import asyncio
import math
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

import httpx

from ugv.sim import SimWorld

MIN_CM = 2.0
MAX_CM = 400.0


@dataclass(frozen=True)
class SensorReading:
    distance_cm: float | None
    pir: bool
    at: float


def _distance(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not math.isfinite(v) or not (MIN_CM <= v <= MAX_CM):
        return None
    return float(v)


def _pir(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v == 1
    return False


def parse_payload(data: dict, now: float) -> SensorReading:
    """{"distance_cm": 42.5, "pir": 1} — ระยะนอก 2–400 หรือไม่ใช่ตัวเลข = None (ไม่ทราบ ไม่ถือว่าทางโล่ง)"""
    return SensorReading(_distance(data.get("distance_cm")), _pir(data.get("pir")), now)


def is_fresh(r: SensorReading | None, now: float, stale_s: float) -> bool:
    return r is not None and (now - r.at) <= stale_s


class SensorSource(Protocol):
    latest: SensorReading | None
    connected: bool

    async def run(self) -> None: ...


class HttpSensorSource:
    def __init__(
        self,
        url: str,
        timeout_s: float,
        period_s: float = 0.1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.url = url.rstrip("/")
        self.period_s = period_s
        self._clock = clock
        self._http = httpx.AsyncClient(timeout=timeout_s)
        self.latest: SensorReading | None = None
        self.connected = False

    def set_url(self, url: str) -> None:
        self.url = url.rstrip("/")

    async def poll_once(self) -> None:
        if not self.url:
            self.connected = False
            return
        try:
            r = await self._http.get(f"{self.url}/sensors")
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, dict):
                raise ValueError("payload is not an object")
            self.latest = parse_payload(data, self._clock())
            self.connected = True
        except Exception:
            self.connected = False

    async def run(self) -> None:
        try:
            while True:
                await self.poll_once()
                await asyncio.sleep(self.period_s)
        finally:
            await self._http.aclose()


class SimSensorSource:
    def __init__(self, world: SimWorld, period_s: float = 0.1, clock: Callable[[], float] = time.monotonic) -> None:
        self.world = world
        self.period_s = period_s
        self._clock = clock
        self.latest: SensorReading | None = None
        self.connected = False

    async def run(self) -> None:
        while True:
            self.world.step(self.period_s)
            self.latest = SensorReading(self.world.distance_cm, self.world.pir, self._clock())
            self.connected = True
            await asyncio.sleep(self.period_s)
