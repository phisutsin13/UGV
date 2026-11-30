import time


def test_state_endpoint(client):
    assert client.get("/api/state").json()["simulation"] is True


def test_mode_switch(client):
    assert client.post("/api/mode", json={"mode": "auto"}).status_code == 200
    assert client.get("/api/state").json()["mode"] == "auto"
    assert client.post("/api/mode", json={"mode": "manual"}).status_code == 200
    assert client.get("/api/state").json()["mode"] == "manual"


def test_mode_rejects_unknown(client):
    assert client.post("/api/mode", json={"mode": "fly"}).status_code == 422


def test_estop_blocks_auto_until_reset(client):
    assert client.post("/api/estop").status_code == 200
    assert client.get("/api/state").json()["estop"] is True
    assert client.post("/api/mode", json={"mode": "auto"}).status_code == 409
    assert client.post("/api/estop/reset").status_code == 200
    assert client.get("/api/state").json()["estop"] is False
    assert client.post("/api/mode", json={"mode": "auto"}).status_code == 200


def test_drive_validation(client):
    assert client.post("/api/drive", json={"left": 5, "right": 0}).status_code == 422
    assert client.post("/api/drive", json={"left": 0.1}).status_code == 422
    assert client.post("/api/drive", json={"left": 0.1, "right": 0.1}).status_code == 200


def test_drive_moves_then_expires(client):
    client.post("/api/drive", json={"left": 0.2, "right": 0.2})
    time.sleep(0.3)
    assert client.get("/api/state").json()["ugv"]["left"] > 0
    time.sleep(1.4)  # ไม่ส่งซ้ำ → หมดอายุ → หยุด
    assert client.get("/api/state").json()["ugv"]["left"] == 0


def test_ws_pushes_state(client):
    with client.websocket_connect("/ws") as ws:
        data = ws.receive_json()
    assert "sensor" in data and "mode" in data


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "หยุดฉุกเฉิน" in r.text


def test_static_served(client):
    assert client.get("/static/style.css").status_code == 200


def test_video_stream_returns_mjpeg(client):
    time.sleep(0.4)
    with client.stream("GET", "/video.mjpg") as r:
        assert r.headers["content-type"].startswith("multipart/x-mixed-replace")
        first = next(r.iter_bytes())
        assert b"--frame" in first


def test_devices_api_in_simulation_is_409(client):
    assert client.post("/api/devices", json={"ugv_ip": "10.0.0.1"}).status_code == 409
    assert client.post("/api/devices/scan").status_code == 409


def test_devices_api_real_mode(tmp_path):
    from fastapi.testclient import TestClient

    from tests.conftest import make_settings
    from ugv.app import create_app

    s = make_settings(tmp_path, simulation=False, ugv_ip="10.0.0.1", sensor_url="http://10.0.0.2")
    with TestClient(create_app(s)) as c:
        r = c.post("/api/devices", json={"ugv_ip": "192.168.43.20", "sensor_url": "192.168.43.60"})
        assert r.status_code == 200
        st = c.get("/api/state").json()
        assert st["ugv"]["ip"] == "192.168.43.20" and st["devices"]["sensor_url"] == "http://192.168.43.60"
        assert c.post("/api/devices", json={"ugv_ip": "bad host/x"}).status_code == 422
        assert c.post("/api/devices/scan").status_code == 200


def test_speed_scales_drive(client):
    assert client.post("/api/speed", json={"level": "bogus"}).status_code == 422
    client.post("/api/speed", json={"level": "slow"})
    assert client.get("/api/state").json()["speed"] == "slow"
    client.post("/api/drive", json={"left": 1, "right": 1})
    time.sleep(0.3)
    slow = client.get("/api/state").json()["ugv"]["left"]
    client.post("/api/speed", json={"level": "fast"})
    client.post("/api/drive", json={"left": 1, "right": 1})
    time.sleep(0.3)
    assert client.get("/api/state").json()["ugv"]["left"] > slow > 0


def test_lights_gimbal_steady_raw(client):
    assert client.post("/api/lights", json={"io4": True}).status_code == 200
    assert client.get("/api/state").json()["lights"] == {"io4": True, "io5": False}
    assert client.post("/api/gimbal", json={"pan": 30, "tilt": 10}).status_code == 200
    assert client.post("/api/gimbal", json={"pan": 999, "tilt": 0}).status_code == 422
    assert client.post("/api/steady", json={"on": True}).status_code == 200
    g = client.get("/api/state").json()["gimbal"]
    assert g == {"pan": 30, "tilt": 10, "steady": True}
    assert client.post("/api/raw", json={"cmd": {"T": 130}}).json()["ok"] is True
    client.post("/api/estop")
    assert client.post("/api/raw", json={"cmd": {"T": 130}}).status_code == 409
