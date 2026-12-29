"""Local web server: the overlay page for OBS and the private control panel.

It listens on 127.0.0.1 only, so nothing outside this PC can reach it, and it
refuses requests that come from other websites open in a browser.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .core import Core
from .settings import save_env_value
from .state import ActionError

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class Hub:
    """Keeps track of open overlay and panel pages and pushes updates to them."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self.overlays: set[WebSocket] = set()
        self.panels: set[WebSocket] = set()

    async def _send_all(self, sockets: set[WebSocket], payload: dict[str, Any]) -> None:
        for ws in list(sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                sockets.discard(ws)

    async def broadcast(self) -> None:
        await self._send_all(self.overlays, self.core.store.overlay_view())
        await self._send_all(self.panels, self.core.panel_view())


def create_app(core: Core, port: int, env_path: Path | None = None) -> FastAPI:
    store = core.store
    hub = Hub(core)
    core.broadcast = hub.broadcast
    core.obs.on_change = hub.broadcast

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        obs_task = asyncio.create_task(core.obs.run())
        yield
        obs_task.cancel()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}

    def is_local(headers) -> bool:
        """True only for our own pages, not for other websites or other machines."""
        if headers.get("host") not in allowed_hosts:
            return False
        origin = headers.get("origin")
        return origin is None or origin in allowed_origins

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if not is_local(request.headers):
            return JSONResponse({"error": "Not allowed."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    async def root():
        return RedirectResponse("/panel")

    @app.get("/overlay")
    async def overlay():
        return FileResponse(WEB_DIR / "overlay.html")

    @app.get("/panel")
    async def panel():
        return FileResponse(WEB_DIR / "panel.html")

    async def read_json(request: Request) -> dict[str, Any]:
        try:
            body = await request.json()
        except Exception:
            body = None
        if not isinstance(body, dict):
            raise ActionError("That request was not understood.")
        return body

    def refused(err: Exception) -> JSONResponse:
        return JSONResponse({"error": str(err)}, status_code=400)

    @app.post("/api/action")
    async def action(request: Request):
        try:
            return {"did": await core.run(await read_json(request), source="panel")}
        except ActionError as err:
            return refused(err)

    @app.post("/api/confirm")
    async def confirm(request: Request):
        """Stream start/stop. Only this page-click route can approve it."""
        try:
            body = await read_json(request)
            return {"did": await core.confirm(body.get("id"), bool(body.get("accept")))}
        except ActionError as err:
            return refused(err)

    @app.post("/api/obs-password")
    async def obs_password(request: Request):
        try:
            password = (await read_json(request)).get("password")
            if not isinstance(password, str) or not password or len(password) > 200:
                raise ActionError("Enter the password from OBS.")
            if env_path:
                save_env_value(env_path, "OBS_WEBSOCKET_PASSWORD", password)
            core.obs.set_password(password)
            return {"did": "Saved."}
        except (ActionError, ValueError) as err:
            return refused(err)

    async def serve_socket(ws: WebSocket, group: set[WebSocket], view) -> None:
        if not is_local(ws.headers):
            await ws.close(code=1008)
            return
        await ws.accept()
        group.add(ws)
        try:
            await ws.send_json(view())
            while True:
                # Pages only listen. Anything they send is ignored, so the
                # overlay can never be used to give commands.
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            group.discard(ws)

    @app.websocket("/ws/overlay")
    async def ws_overlay(ws: WebSocket):
        await serve_socket(ws, hub.overlays, store.overlay_view)

    @app.websocket("/ws/panel")
    async def ws_panel(ws: WebSocket):
        await serve_socket(ws, hub.panels, core.panel_view)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
