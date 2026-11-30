import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.conftest import make_settings
from ugv.app import create_app
from ugv.auth import Auth

PW = "s3cret-pass"


@pytest.fixture
def secured(tmp_path):
    with TestClient(create_app(make_settings(tmp_path, password=PW))) as c:
        yield c


def test_no_password_open(client):
    assert client.get("/api/state").status_code == 200
    assert client.get("/api/auth").json() == {"required": False, "authenticated": True}


def test_password_required_401(secured):
    assert secured.get("/api/auth").json() == {"required": True, "authenticated": False}
    assert secured.get("/api/state").status_code == 401
    assert secured.post("/api/drive", json={"left": 0.1, "right": 0.1}).status_code == 401
    assert secured.post("/api/estop").status_code == 401
    assert secured.post("/api/mode", json={"mode": "auto"}).status_code == 401
    assert secured.get("/video.mjpg").status_code == 401


def test_page_and_static_are_public_so_login_form_can_load(secured):
    assert secured.get("/").status_code == 200
    assert secured.get("/static/app.js").status_code == 200


def test_wrong_password_401(secured):
    r = secured.post("/api/login", json={"password": "nope"})
    assert r.status_code == 401 and "session" not in r.cookies
    assert secured.get("/api/state").status_code == 401


def test_login_sets_cookie_and_allows(secured):
    r = secured.post("/api/login", json={"password": PW})
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert secured.get("/api/state").status_code == 200
    assert secured.get("/api/auth").json()["authenticated"] is True
    assert secured.post("/api/drive", json={"left": 0, "right": 0}).status_code == 200


def test_ws_rejected_without_cookie(secured):
    with pytest.raises(WebSocketDisconnect):
        with secured.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_ws_allowed_with_cookie(secured):
    secured.post("/api/login", json={"password": PW})
    with secured.websocket_connect("/ws") as ws:
        assert "sensor" in ws.receive_json()


def test_login_is_rate_limited(secured):
    codes = [secured.post("/api/login", json={"password": "x"}).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    # แม้รหัสถูกก็ต้องรอ (กันเดารหัส)
    assert secured.post("/api/login", json={"password": PW}).status_code == 429


def test_token_tamper_and_expiry():
    a = Auth("pw")
    tok = a.make_token(1000.0)
    assert a.verify_token(tok, 1001.0)
    assert not a.verify_token(tok, 1000.0 + 31 * 86400)
    exp, sig = tok.split(".")
    assert not a.verify_token(f"{int(exp) + 999999}.{sig}", 1001.0)
    assert not a.verify_token("garbage", 1001.0)
    assert not a.verify_token("", 1001.0)
    assert not Auth("other").verify_token(tok, 1001.0)  # เปลี่ยนรหัส → cookie เก่าใช้ไม่ได้


def test_empty_password_disables_auth():
    a = Auth("")
    assert not a.enabled and a.verify_token(None, 0)
