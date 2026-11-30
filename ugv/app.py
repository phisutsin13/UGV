"""FastAPI: REST + WebSocket + MJPEG"""
import asyncio
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ugv.auth import COOKIE, MAX_AGE_S, Auth
from ugv.config import Settings
from ugv.robot import RobotService

STATIC = Path(__file__).parent / "static"
WS_PERIOD_S = 0.2


class ModeBody(BaseModel):
    mode: Literal["manual", "auto"]


class LoginBody(BaseModel):
    password: str


class DevicesBody(BaseModel):
    ugv_ip: str | None = Field(default=None, max_length=300)
    sensor_url: str | None = Field(default=None, max_length=300)


class DriveBody(BaseModel):
    left: float = Field(ge=-1, le=1)
    right: float = Field(ge=-1, le=1)


def create_app(settings: Settings) -> FastAPI:
    robot = RobotService(settings)
    auth = Auth(settings.password)

    def require_auth(request: Request) -> None:
        if not auth.verify_token(request.cookies.get(COOKIE)):
            raise HTTPException(401, "ต้องใส่รหัสผ่าน")

    guard = [Depends(require_auth)]

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await robot.start()
        try:
            yield
        finally:
            await robot.stop()

    app = FastAPI(title="UGV Control", lifespan=lifespan)
    app.state.robot = robot
    app.state.settings = settings

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/auth")
    async def auth_status(request: Request):
        return {"required": auth.enabled, "authenticated": auth.verify_token(request.cookies.get(COOKIE))}

    @app.post("/api/login")
    async def login(body: LoginBody, request: Request, response: Response):
        key = request.client.host if request.client else "?"
        if auth.blocked(key):
            raise HTTPException(429, "ลองผิดหลายครั้งเกินไป รอสักครู่")
        if not auth.check_password(body.password):
            auth.record_failure(key)
            raise HTTPException(401, "รหัสผ่านไม่ถูกต้อง")
        auth.clear_failures(key)
        response.set_cookie(COOKIE, auth.make_token(), max_age=MAX_AGE_S, httponly=True, samesite="lax")
        return {"ok": True}

    @app.get("/api/state", dependencies=guard)
    async def state():
        return robot.snapshot()

    @app.post("/api/mode", dependencies=guard)
    async def mode(body: ModeBody):
        try:
            robot.set_mode(body.mode)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.post("/api/drive", dependencies=guard)
    async def drive(body: DriveBody):
        robot.manual_drive(body.left, body.right)
        return {"ok": True}

    @app.post("/api/devices", dependencies=guard)
    async def devices(body: DevicesBody):
        try:
            robot.set_devices(body.ugv_ip, body.sensor_url)
        except ValueError as e:
            if robot.settings.simulation:
                raise HTTPException(409, str(e))
            raise HTTPException(422, str(e))
        return {"ok": True}

    @app.post("/api/devices/scan", dependencies=guard)
    async def devices_scan():
        try:
            robot.request_scan()
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.post("/api/estop", dependencies=guard)
    async def estop():
        robot.estop()
        return {"ok": True}

    @app.post("/api/estop/reset", dependencies=guard)
    async def estop_reset():
        robot.reset_estop()
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        if not auth.verify_token(websocket.cookies.get(COOKIE)):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while True:
                await websocket.send_json(robot.snapshot())
                await asyncio.sleep(WS_PERIOD_S)
        except (WebSocketDisconnect, RuntimeError):
            pass

    @app.get("/video.mjpg", dependencies=guard)
    async def video():
        return StreamingResponse(
            robot.camera.mjpeg_chunks(), media_type="multipart/x-mixed-replace; boundary=frame"
        )

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
