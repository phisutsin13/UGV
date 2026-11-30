"""โลกจำลอง: รถจำลองกับเซ็นเซอร์จำลองใช้ร่วมกัน"""
import math
import random

COLLISION_CM = 15.0
MAX_RANGE_CM = 400.0


class SimWorld:
    def __init__(self) -> None:
        self._rng = random.Random()
        self.left = 0.0
        self.right = 0.0
        self.distance_cm = 150.0
        self.pir = False
        self.t = 0.0
        self.battery_v = 11.8
        self._turn_t = 0.0
        self._turned = False
        self._pir_next = 5.0
        self.seed(0)

    def seed(self, n: int) -> None:
        self._rng = random.Random(n)
        self._pir_next = self.t + self._rng.uniform(5, 15)

    @property
    def roll(self) -> float:
        return round(2.0 * math.sin(self.t * 0.7), 2)

    @property
    def pitch(self) -> float:
        return round(1.5 * math.sin(self.t * 0.4 + 1), 2)

    def step(self, dt: float) -> None:
        self.t += dt
        self.battery_v = max(9.0, self.battery_v - 0.0002 * dt)
        avg = (self.left + self.right) / 2
        turning = abs(self.left - self.right) > 0.05 and abs(self.left + self.right) < 0.05
        if turning:
            self._turn_t += dt
            if not self._turned and self._turn_t >= 0.4:
                self.distance_cm = self._rng.uniform(30, 300)
                self._turned = True
        else:
            self._turn_t = 0.0
            self._turned = False
            self.distance_cm -= avg * 100 * dt
            self.distance_cm = min(MAX_RANGE_CM, max(COLLISION_CM, self.distance_cm))
        if self.t >= self._pir_next:
            self.pir = not self.pir
            self._pir_next = self.t + self._rng.uniform(5, 15)
