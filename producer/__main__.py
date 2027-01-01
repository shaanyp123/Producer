"""Start Producer:  python -m producer"""

from __future__ import annotations

import logging
import os
import threading
import webbrowser
from pathlib import Path

import uvicorn

from .config import Config
from .core import Core
from . import logs, ticker
from .library import Library
from .obs import ObsClient
from .server import create_app
from .settings import load_env
from .state import Store
from .updater import RESTART_CODE, Updater

ROOT = Path(__file__).resolve().parent.parent


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def main() -> None:
    env_path = ROOT / ".env"
    load_env(env_path)
    port = env_int("PRODUCER_PORT", 4747)
    if logs.already_running(port):
        # A second copy can't share the address, and two copies would fight over the microphone and OBS.
        print()
        print("  PRODUCER is already running in another window.")
        print(f"  Use that one: http://127.0.0.1:{port}/panel")
        print("  If you can't find its window, restart your PC or end 'python' in Task Manager, then try again.")
        print()
        raise SystemExit(0)
    log_file = logs.start(ROOT / "data" / "logs")
    logging.getLogger("producer").info("Producer started")
    store = Store(ROOT / "data" / "state.json", Library(ROOT / "data" / "widgets"))
    store.add_log("Producer started", source="system")
    obs = ObsClient(
        password=os.environ.get("OBS_WEBSOCKET_PASSWORD", ""),
        port=env_int("OBS_WEBSOCKET_PORT", 4455),
    )

    def restart() -> None:
        # Everything is already saved to disk; start.bat starts Producer again.
        threading.Timer(1.0, os._exit, [RESTART_CODE]).start()

    def not_now() -> str | None:
        return "You're live. Update after the stream, because it restarts Producer." if obs.streaming else None

    updater = Updater(ROOT, restart, not_now)
    core = Core(store, obs)
    core.clips.folder = ROOT / "data" / "replays"
    app = create_app(core, port, env_path, Config(ROOT / "data" / "config.json"), updater=updater)
    app.state.log_file = log_file

    base = f"http://127.0.0.1:{port}"
    print()
    print("  PRODUCER is running. Keep this window open while you stream.")
    print(f"  Control panel (left monitor):  {base}/panel")
    print(f"  Overlay (OBS Browser Source):  {base}/overlay")
    print("  To stop: close this window.")
    print()
    if os.environ.get("PRODUCER_OPEN_PANEL", "1") != "0":
        threading.Timer(1.0, lambda: webbrowser.open(f"{base}/panel")).start()

    ticker.serve(port + 1)     # the market ticker's own page, at a separate local address (see ticker.py)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
