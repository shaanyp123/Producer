"""Local web server: the overlay page for OBS and the private control panel.

It listens on 127.0.0.1 only, so nothing outside this PC can reach it, and it
refuses requests that come from other websites open in a browser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .state import ActionError, Store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class Hub:
    """Keeps track of open overlay and panel pages and pushes updates to them."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.overlays: set[WebSocket] = set()
        self.panels: set[WebSocket] = set()

    async def _send_all(self, sockets: set[WebSocket], payload: dict[str, Any]) -> None:
        for ws in list(sockets):
            try:
                await ws.send_json(payload)
            except Exception:
                sockets.discard(ws)

    async def broadcast(self) -> None:
        await self._send_all(self.overlays, self.store.overlay_view())
        await self._send_all(self.panels, self.store.panel_view())


def create_app(store: Store, port: int) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hub = Hub(store)
    app.state.hub = hub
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

    @app.post("/api/action")
    async def action(request: Request):
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "That request was not understood."}, status_code=400)
        try:
            did = store.apply(body, source="panel")
        except ActionError as err:
            return JSONResponse({"error": str(err)}, status_code=400)
        await hub.broadcast()
        return {"did": did}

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
        await serve_socket(ws, hub.panels, store.panel_view)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
