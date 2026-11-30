"""ค้นหารถและ ESP32 เซ็นเซอร์ในวง WiFi/ฮอตสปอตอัตโนมัติ (IP เปลี่ยนทุกครั้งที่เปิดฮอตสปอต)

รถ: ยิงคำสั่งอ่านค่าอย่างเดียว {"T":130} ไปทุก IP ในวง /24 — ไม่เคยส่งคำสั่งวิ่งระหว่างค้นหา
เซ็นเซอร์: ลองชื่อ mDNS ugv-sensor.local ก่อน แล้วสแกนหา /sensors"""
import asyncio
import ipaddress
from typing import Awaitable, Callable

import httpx

from ugv.netutil import local_ip
from ugv.ugv_client import compact

SENSOR_MDNS_URL = "http://ugv-sensor.local"
CONCURRENCY = 64


def local_subnet() -> ipaddress.IPv4Network:
    return ipaddress.ip_network(f"{local_ip()}/24", strict=False)


async def _probe_ugv(http: httpx.AsyncClient, ip: str) -> bool:
    try:
        r = await http.get(f"http://{ip}/js", params={"json": compact({"T": 130})})
        data = r.json() if r.status_code == 200 else None
    except Exception:
        return False
    return isinstance(data, dict) and "T" in data


async def _probe_sensor(http: httpx.AsyncClient, base: str) -> bool:
    try:
        r = await http.get(f"{base}/sensors")
        data = r.json() if r.status_code == 200 else None
    except Exception:
        return False
    return isinstance(data, dict) and "distance_cm" in data


async def _scan(net: ipaddress.IPv4Network, probe: Callable[[str], Awaitable[bool]]) -> str | None:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def one(ip: str) -> str | None:
        async with sem:
            return ip if await probe(ip) else None

    tasks = [asyncio.create_task(one(str(h))) for h in net.hosts()]
    try:
        for fut in asyncio.as_completed(tasks):
            found = await fut
            if found:
                return found
        return None
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def find_ugv(net: ipaddress.IPv4Network, timeout_s: float = 0.4) -> str | None:
    async with httpx.AsyncClient(timeout=timeout_s) as http:
        return await _scan(net, lambda ip: _probe_ugv(http, ip))


async def find_sensor(net: ipaddress.IPv4Network, timeout_s: float = 0.4) -> str | None:
    """คืน base URL เช่น "http://ugv-sensor.local" หรือ "http://192.168.43.60" """
    async with httpx.AsyncClient(timeout=max(timeout_s, 1.0)) as http:
        if await _probe_sensor(http, SENSOR_MDNS_URL):
            return SENSOR_MDNS_URL
    async with httpx.AsyncClient(timeout=timeout_s) as http:
        ip = await _scan(net, lambda ip: _probe_sensor(http, f"http://{ip}"))
    return f"http://{ip}" if ip else None
