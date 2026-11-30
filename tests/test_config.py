from ugv.config import Settings


def test_defaults_are_simulation():
    s = Settings(_env_file=None)
    assert s.simulation is True and s.camera_source == "sim" and s.max_speed == 0.3


def test_env_override(monkeypatch):
    monkeypatch.setenv("UGV_UGV_IP", "192.168.1.50")
    monkeypatch.setenv("UGV_SIMULATION", "false")
    s = Settings(_env_file=None)
    assert s.ugv_ip == "192.168.1.50" and s.simulation is False


def test_max_speed_capped_at_hard_limit():
    assert Settings(_env_file=None, max_speed=0.9).max_speed == 0.5
