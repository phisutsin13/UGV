"""ตรรกะออโต้ล้วน (ไม่มี I/O): เดินหน้า ชะลอเมื่อใกล้ ถอยแล้วเลี้ยวหลบ ติดซ้ำหมุนนานขึ้น เซ็นเซอร์ขาด → หยุด
PIR ไม่มีผลต่อการขับ"""
from dataclasses import dataclass, field, replace
from enum import Enum

from ugv.sensors import SensorReading, is_fresh

OBSTACLE_WINDOW_S = 10.0
FLIP_WINDOW_S = 3.0
MAX_TURN_FACTOR = 3


class Phase(str, Enum):
    CRUISE = "CRUISE"
    SLOW = "SLOW"
    BACKUP = "BACKUP"
    TURN = "TURN"
    HALT = "HALT"


@dataclass
class AutoState:
    phase: Phase = Phase.CRUISE
    until: float = 0.0
    turn_dir: int = 1
    recent_obstacles: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class AutoParams:
    cruise: float = 0.25
    slow: float = 0.12
    turn: float = 0.2
    slow_cm: float = 60.0
    stop_cm: float = 25.0
    backup_s: float = 0.6
    turn_s: float = 0.8
    stale_s: float = 1.0


Result = tuple[float, float, AutoState, str]


def decide(state: AutoState, reading: SensorReading | None, now: float, p: AutoParams) -> Result:
    if not is_fresh(reading, now, p.stale_s):
        return 0.0, 0.0, replace(state, phase=Phase.HALT, until=0.0), "รอข้อมูลเซ็นเซอร์ (เซ็นเซอร์ขาด)"

    if state.phase == Phase.BACKUP:
        if now < state.until:
            return -p.slow, -p.slow, state, "กำลังถอยหลบสิ่งกีดขวาง"
        recent = [t for t in state.recent_obstacles if now - t <= OBSTACLE_WINDOW_S]
        k = max(1, min(len(recent), MAX_TURN_FACTOR))
        state = replace(state, phase=Phase.TURN, until=now + p.turn_s * k)

    if state.phase == Phase.TURN:
        if now < state.until:
            d = state.turn_dir
            return p.turn * d, -p.turn * d, state, "กำลังหมุนหาทางใหม่"

    dist = reading.distance_cm  # type: ignore[union-attr]
    if dist is None or dist < p.stop_cm:
        recent = [t for t in state.recent_obstacles if now - t <= OBSTACLE_WINDOW_S]
        turn_dir = state.turn_dir
        if recent and now - recent[-1] <= FLIP_WINDOW_S:
            turn_dir = -turn_dir
        recent.append(now)
        new = replace(
            state, phase=Phase.BACKUP, until=now + p.backup_s, turn_dir=turn_dir, recent_obstacles=recent
        )
        why = "ไม่ทราบระยะ ถอยเพื่อความปลอดภัย" if dist is None else "สิ่งกีดขวางใกล้มาก ถอยหลบ"
        return -p.slow, -p.slow, new, why

    if dist < p.slow_cm:
        frac = (dist - p.stop_cm) / (p.slow_cm - p.stop_cm)
        v = p.slow + (p.cruise - p.slow) * frac
        return v, v, replace(state, phase=Phase.SLOW), "ใกล้สิ่งกีดขวาง ชะลอ"

    return p.cruise, p.cruise, replace(state, phase=Phase.CRUISE), "ทางโล่ง"
