"""ค่าตั้งทั้งหมดของโปรแกรม อ่านจาก .env (ขึ้นต้นด้วย UGV_)"""
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

HARD_MAX_SPEED = 0.5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="UGV_", env_file=".env", extra="ignore")

    simulation: bool = True
    ugv_ip: str = ""
    sensor_url: str = ""
    camera_source: str = "sim"
    max_speed: float = 0.3
    heartbeat_s: float = 0.5
    manual_timeout_s: float = 1.0
    sensor_stale_s: float = 1.0
    http_timeout_s: float = 0.5
    host: str = "0.0.0.0"
    port: int = 8000
    password: str = ""
    data_dir: str = "data"
    scan_interval_s: float = 10.0

    @field_validator("max_speed")
    @classmethod
    def _cap_speed(cls, v: float) -> float:
        return max(0.0, min(v, HARD_MAX_SPEED))


@lru_cache
def get_settings() -> Settings:
    return Settings()
