"""FastAPI: REST + WebSocket + MJPEG"""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ugv.config import Settings
from ugv.robot import RobotService

STATIC = Path(__file__).parent / "static"
WS_PERIOD_S = 0.2


class ModeBody(BaseModel):
    mode: Literal["manual", "auto"]


class DriveBody(BaseModel):
    left: float = Field(ge=-1, le=1)
    right: float = Field(ge=-1, le=1)


def create_app(settings: Settings) -> FastAPI:
    robot = RobotService(settings)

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

    @app.get("/api/state")
    async def state():
        return robot.snapshot()

    @app.post("/api/mode")
    async def mode(body: ModeBody):
        try:
            robot.set_mode(body.mode)
        except ValueError as e:
            raise HTTPException(409, str(e))
        return {"ok": True}

    @app.post("/api/drive")
    async def drive(body: DriveBody):
        robot.manual_drive(body.left, body.right)
        return {"ok": True}

    @app.post("/api/estop")
    async def estop():
        robot.estop()
        return {"ok": True}

    @app.post("/api/estop/reset")
    async def estop_reset():
        robot.reset_estop()
        return {"ok": True}

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            while True:
                await websocket.send_json(robot.snapshot())
                await asyncio.sleep(WS_PERIOD_S)
        except (WebSocketDisconnect, RuntimeError):
            pass

    @app.get("/video.mjpg")
    async def video():
        return StreamingResponse(
            robot.camera.mjpeg_chunks(), media_type="multipart/x-mixed-replace; boundary=frame"
        )

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
