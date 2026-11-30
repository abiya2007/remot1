"""FastAPI server and WebSocket hub for the Bluetooth TV Remote web app."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .bluetooth_manager import BluetoothTVManager
from .network import get_mobile_access_info
from .profiles import CONFIG_PATH, RemoteConfig, TVState

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


class RadioToggleRequest(BaseModel):
    turn_on: bool


class ScanRequest(BaseModel):
    timeout: float = Field(default=5.0, ge=1.0, le=20.0)


class ConnectRequest(BaseModel):
    kind: Literal["ble", "serial", "simulator"]
    address: str | None = None
    port: str | None = None
    baudrate: int = 9600
    name: str | None = None


class GattSelectRequest(BaseModel):
    uuid: str


class RemoteCommandRequest(BaseModel):
    command: str
    value: int | None = None


class ConfigUpdateRequest(BaseModel):
    payload_format: Literal["text", "json", "hex"] | None = None
    append_newline: bool | None = None
    favorites: list[dict[str, Any]] | None = None
    key_map: dict[str, str] | None = None


class ConnectionHub:
    """Broadcasts live Bluetooth & TV state events to all connected WebSocket browsers."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.clients.discard(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.clients.discard(ws)


def create_app(config_path: Path = CONFIG_PATH) -> FastAPI:
    config = RemoteConfig.load(config_path)
    tv_state = TVState()
    hub = ConnectionHub()
    manager = BluetoothTVManager(config=config, tv_state=tv_state, on_event=hub.broadcast)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await manager.disconnect()

    app = FastAPI(title="Bluetooth TV Remote", version="1.0.0", lifespan=lifespan)
    app.state.manager = manager
    app.state.config = config
    app.state.config_path = config_path
    app.state.tv_state = tv_state
    app.state.hub = hub

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        index_file = FRONTEND_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="Frontend assets not found")
        return FileResponse(str(index_file))

    @app.get("/manifest.webmanifest")
    async def manifest() -> FileResponse:
        manifest_file = FRONTEND_DIR / "manifest.webmanifest"
        if not manifest_file.exists():
            raise HTTPException(status_code=404, detail="Manifest not found")
        return FileResponse(str(manifest_file), media_type="application/manifest+json")

    @app.get("/api/network")
    async def get_network(request: Request) -> dict[str, Any]:
        port = request.url.port or 8765
        return get_mobile_access_info(port=port)

    @app.get("/api/status")
    async def get_status() -> dict[str, Any]:
        diag = await manager.get_diagnostics()
        return {
            "diagnostics": diag.to_dict(),
            "connection": manager.status_snapshot(),
            "config": {
                "payload_format": config.payload_format,
                "append_newline": config.append_newline,
                "selected_characteristic_uuid": config.selected_characteristic_uuid,
                "favorites": config.favorites,
                "key_map": config.key_map,
            },
        }

    @app.post("/api/bluetooth/radio")
    async def toggle_radio(req: RadioToggleRequest) -> dict[str, Any]:
        result = await manager.set_radio_state(req.turn_on)
        await hub.broadcast({"type": "diagnostics", "diagnostics": (await manager.get_diagnostics()).to_dict()})
        return result

    @app.post("/api/bluetooth/scan")
    async def scan_bluetooth(req: ScanRequest | None = None) -> dict[str, Any]:
        timeout = req.timeout if req else 5.0
        return await manager.scan_devices(timeout=timeout)

    @app.post("/api/bluetooth/connect")
    async def connect_device(req: ConnectRequest) -> dict[str, Any]:
        if req.kind == "simulator":
            return await manager.connect_simulator(req.name or "Living Room Smart TV (Simulator)")
        if req.kind == "serial":
            port = req.port or req.address
            if not port:
                raise HTTPException(status_code=400, detail="Serial COM port is required")
            res = await manager.connect_serial(port=port, baudrate=req.baudrate, name=req.name)
            if not res.get("connected"):
                raise HTTPException(status_code=400, detail=res.get("error", "Serial connection failed"))
            return res
        if req.kind == "ble":
            if not req.address:
                raise HTTPException(status_code=400, detail="BLE address is required")
            res = await manager.connect_ble(address=req.address, name=req.name)
            if not res.get("connected"):
                raise HTTPException(status_code=400, detail=res.get("error", "BLE connection failed"))
            return res
        raise HTTPException(status_code=400, detail="Unsupported connection kind")

    @app.post("/api/bluetooth/disconnect")
    async def disconnect_device() -> dict[str, Any]:
        return await manager.disconnect()

    @app.get("/api/bluetooth/gatt")
    async def get_gatt() -> dict[str, Any]:
        return {
            "mode": manager.mode,
            "selected_characteristic": config.selected_characteristic_uuid,
            "characteristics": manager.get_gatt_characteristics(),
        }

    @app.post("/api/bluetooth/gatt/select")
    async def select_gatt(req: GattSelectRequest) -> dict[str, Any]:
        ok = manager.select_characteristic(req.uuid)
        if not ok:
            raise HTTPException(status_code=400, detail="Characteristic not found or not writable")
        return {"ok": True, "selected_characteristic": config.selected_characteristic_uuid}

    @app.post("/api/remote/command")
    async def send_command(req: RemoteCommandRequest) -> dict[str, Any]:
        return await manager.send_remote_command(req.command, value=req.value)

    @app.get("/api/config")
    async def get_config() -> dict[str, Any]:
        return {
            "payload_format": config.payload_format,
            "append_newline": config.append_newline,
            "selected_characteristic_uuid": config.selected_characteristic_uuid,
            "favorites": config.favorites,
            "key_map": config.key_map,
        }

    @app.post("/api/config")
    async def update_config(req: ConfigUpdateRequest) -> dict[str, Any]:
        if req.payload_format is not None:
            config.payload_format = req.payload_format
        if req.append_newline is not None:
            config.append_newline = req.append_newline
        if req.favorites is not None:
            cleaned: list[dict[str, Any]] = []
            for item in req.favorites:
                try:
                    ch = max(1, min(999, int(item["channel"])))
                    name = str(item.get("name") or f"CH {ch}").strip()[:24]
                    cleaned.append({"channel": ch, "name": name})
                except (KeyError, TypeError, ValueError):
                    continue
            if cleaned:
                config.favorites = cleaned
                for fav in cleaned:
                    tv_state.channels[fav["channel"]] = fav["name"]
        if req.key_map is not None:
            for k, v in req.key_map.items():
                config.key_map[str(k).upper()] = str(v)
        config.save(config_path)
        await hub.broadcast({"type": "config", "favorites": config.favorites})
        return {"ok": True, "favorites": config.favorites, "payload_format": config.payload_format}

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await hub.connect(ws)
        try:
            await ws.send_json({"type": "snapshot", **manager.status_snapshot()})
            while True:
                data = await ws.receive_json()
                action = data.get("action")
                if action == "command":
                    cmd = str(data.get("command", ""))
                    val = data.get("value")
                    await manager.send_remote_command(cmd, value=int(val) if val is not None else None)
                elif action == "ping":
                    await ws.send_json({"type": "pong"})
        except WebSocketDisconnect:
            hub.disconnect(ws)
        except Exception:
            hub.disconnect(ws)

    return app


app = create_app()
