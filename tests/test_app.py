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
