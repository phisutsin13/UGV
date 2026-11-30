"""ควบคุมการขับ: ส่งคำสั่งซ้ำ (heartbeat), จำกัดความเร็ว, หยุดฉุกเฉิน, คำสั่งมือหมดอายุ"""
import asyncio
import math
import time
from typing import Callable

from ugv.ugv_client import UgvClient

FAIL_LIMIT = 3


class DriveController:
    def __init__(
        self,
        client: UgvClient,
        max_speed: float,
        heartbeat_s: float,
        manual_timeout_s: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.max_speed = max_speed
        self.heartbeat_s = heartbeat_s
        self.manual_timeout_s = manual_timeout_s
        self._clock = clock
        self._manual: tuple[float, float, float] | None = None
        self._auto: tuple[float, float] = (0.0, 0.0)
        self.estopped = False
        self.connected = False
        self.last_sent: tuple[float, float] = (0.0, 0.0)
        self._fails = 0
        self._wake = asyncio.Event()

    def _clamp(self, v: float) -> float:
        if not math.isfinite(v):
            return 0.0
        return round(max(-self.max_speed, min(self.max_speed, v)), 3)

    def set_manual(self, left: float, right: float) -> None:
        if self.estopped:
            return
        before = self._current()
        self._manual = (self._clamp(left), self._clamp(right), self._clock())
        self._poke_if_changed(before)

    def set_auto(self, left: float, right: float) -> None:
        if self.estopped:
            return
        before = self._current()
        self._auto = (self._clamp(left), self._clamp(right))
        self._poke_if_changed(before)

    def estop(self) -> None:
        self.estopped = True
        self._manual = None
        self._auto = (0.0, 0.0)
        self._wake.set()

    def reset_estop(self) -> None:
        self.estopped = False
        self._manual = None
        self._auto = (0.0, 0.0)

    def _poke_if_changed(self, before: tuple[float, float]) -> None:
        """คำสั่งที่รถต้องทำเปลี่ยน → ส่งทันที ไม่รอรอบ heartbeat (ปล่อยปุ่มแล้วหยุดไว)"""
        if self._current() != before:
            self._wake.set()

    def _next_wait(self) -> float:
        """รอถึง heartbeat ถัดไป หรือถึงเวลาที่คำสั่งมือหมดอายุ (ถ้าเร็วกว่า) เพื่อหยุดตรงเวลา"""
        if self._manual is not None:
            remaining = self.manual_timeout_s - (self._clock() - self._manual[2])
            return max(0.0, min(self.heartbeat_s, remaining + 0.01))
        return self.heartbeat_s

    def _current(self) -> tuple[float, float]:
        if self.estopped:
            return (0.0, 0.0)
        if self._manual is not None:
            l, r, t = self._manual
            if self._clock() - t <= self.manual_timeout_s:
                return (l, r)
            self._manual = None
        return self._auto

    async def _send(self, left: float, right: float) -> None:
        self.last_sent = (left, right)
        try:
            ok = await self.client.send_speed(left, right)
        except Exception:
            ok = False
        if ok:
            self._fails = 0
            self.connected = True
        else:
            self._fails += 1
            if self._fails >= FAIL_LIMIT:
                self.connected = False

    async def tick(self) -> None:
        left, right = self._current()
        await self._send(left, right)

    async def run(self) -> None:
        try:
            while True:
                await self.tick()
                try:
                    await asyncio.wait_for(self._wake.wait(), self._next_wait())
                except asyncio.TimeoutError:
                    pass
                self._wake.clear()
        finally:
            # ตอนปิด/ถูก cancel ส่งหยุดก่อนออก
            try:
                await asyncio.shield(self._send(0.0, 0.0))
            except BaseException:
                pass
