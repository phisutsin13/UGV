"""คุยกับรถ Waveshare UGV01 ผ่านคำสั่ง JSON ของเฟิร์มแวร์เดิมเท่านั้น (ไม่แก้เฟิร์มแวร์)"""
import json
from typing import Any, Protocol

import httpx

from ugv.sim import SimWorld


def compact(obj: dict) -> str:
    return json.dumps(obj, separators=(",", ":"))


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return float(v)


def parse_status(data: Any) -> dict | None:
    """แปลงคำตอบ {"T":130} เป็นค่าที่หน้าเว็บใช้ — รูปแบบจริงยังไม่ยืนยันกับรถ จึงรับหลายชื่อคีย์
    ไม่มีค่า → None (หน้าเว็บแสดง "ไม่มีข้อมูล")"""
    if not isinstance(data, dict):
        return None
    v = None
    for k in ("v", "voltage", "battery"):
        v = _num(data.get(k))
        if v is not None:
            break
    if v is not None and v > 100:  # เฟิร์มแวร์บางรุ่นส่งหน่วย 0.01 V
        v = round(v / 100, 2)
    return {
        "battery_v": v,
        "roll": _num(data.get("r", data.get("roll"))),
        "pitch": _num(data.get("p", data.get("pitch"))),
    }


class UgvClient(Protocol):
    async def send_speed(self, left: float, right: float) -> bool: ...
    async def get_status(self) -> dict | None: ...
    async def send_raw(self, payload: dict) -> dict | None: ...


class HttpUgvClient:
    def __init__(self, ip: str, timeout_s: float) -> None:
        self.ip = ip
        self._http = httpx.AsyncClient(timeout=timeout_s)

    async def _call(self, payload: dict) -> httpx.Response | None:
        try:
            r = await self._http.get(f"http://{self.ip}/js", params={"json": compact(payload)})
        except Exception:
            return None
        return r if r.status_code == 200 else None

    async def send_speed(self, left: float, right: float) -> bool:
        return await self._call({"T": 1, "L": left, "R": right}) is not None

    async def get_status(self) -> dict | None:
        r = await self._call({"T": 130})
        if r is None:
            return None
        try:
            return parse_status(r.json())
        except Exception:
            return None

    async def send_raw(self, payload: dict) -> dict | None:
        """ส่งคำสั่ง JSON ใดๆ ให้รถ คืนคำตอบ (dict) ถ้าส่งสำเร็จ ไม่สำเร็จ = None"""
        r = await self._call(payload)
        if r is None:
            return None
        try:
            data = r.json()
        except Exception:
            return {"raw": r.text[:200]}
        return data if isinstance(data, dict) else {"raw": data}

    async def aclose(self) -> None:
        await self._http.aclose()


class SimUgvClient:
    def __init__(self, world: SimWorld) -> None:
        self.world = world

    async def send_speed(self, left: float, right: float) -> bool:
        self.world.left, self.world.right = left, right
        return True

    async def get_status(self) -> dict | None:
        w = self.world
        return {"battery_v": round(w.battery_v, 2), "roll": w.roll, "pitch": w.pitch}

    async def send_raw(self, payload: dict) -> dict | None:
        return {"sim": True, "echo": payload}
