import pytest
from fastapi.testclient import TestClient

from ugv.app import create_app
from ugv.config import Settings


def make_settings(tmp_path, **kw):
    base = dict(_env_file=None, simulation=True, heartbeat_s=0.05, camera_source="sim", data_dir=str(tmp_path))
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_settings(tmp_path))) as c:
        yield c
