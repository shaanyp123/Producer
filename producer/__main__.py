"""Start Producer:  python -m producer"""

from __future__ import annotations

import os
import threading
import webbrowser
from pathlib import Path

import uvicorn

from .server import create_app
from .state import Store

ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path) -> None:
    """Read KEY=value lines from .env without printing or logging any of them."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def main() -> None:
    load_env(ROOT / ".env")
    try:
        port = int(os.environ.get("PRODUCER_PORT", "4747"))
    except ValueError:
        port = 4747
    store = Store(ROOT / "data" / "state.json")
    store.add_log("Producer started", source="system")
    app = create_app(store, port)

    base = f"http://127.0.0.1:{port}"
    print()
    print("  PRODUCER is running. Keep this window open while you stream.")
    print(f"  Control panel (left monitor):  {base}/panel")
    print(f"  Overlay (OBS Browser Source):  {base}/overlay")
    print("  To stop: close this window.")
    print()
    if os.environ.get("PRODUCER_OPEN_PANEL", "1") != "0":
        threading.Timer(1.0, lambda: webbrowser.open(f"{base}/panel")).start()

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
