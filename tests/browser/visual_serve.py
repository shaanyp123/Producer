"""Run the real Producer server with one of every kind of widget on screen, for the visual checks."""
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import uvicorn
from producer import ticker
from producer.config import Config
from producer.core import Core
from producer.obs import ObsClient
from producer.server import create_app
from producer.state import Store

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 4767
tmp = pathlib.Path(tempfile.mkdtemp())
store = Store(tmp / "s.json")
for action in (
    {"type": "widget.create", "kind": "counter", "title": "Deaths", "slot": "top-left"},
    {"type": "widget.create", "kind": "counter", "title": "Record", "items": ["W", "L"], "slot": "top-left"},
    {"type": "widget.create", "kind": "timer", "title": "Roshan back", "seconds": 480, "slot": "top-center"},
    {"type": "widget.create", "kind": "goal", "title": "Follower goal", "target": 100, "current": 37, "slot": "top-right"},
    {"type": "widget.create", "kind": "poll", "title": "Next game?", "options": ["Dota", "Chess", "Something with a long name"], "slot": "bottom-left"},
    {"type": "widget.create", "kind": "note", "title": "Now playing", "text": "Ranked, road to Immortal", "slot": "bottom-right"},
    {"type": "widget.create", "kind": "cover", "title": "Cover", "preset": "custom", "left": 760, "top": 560, "width": 400, "height": 160, "label": "Map hidden"},
    {"type": "trade.open", "ticker": "NVDA", "kind": "stock", "side": "long", "entry": 130},
    {"type": "trade.open", "ticker": "SPY", "kind": "stock", "side": "short", "entry": 720, "exit": 724},
    {"type": "poll.vote", "id": "next game?", "item": "Dota", "votes": 7},
    {"type": "poll.vote", "id": "next game?", "item": "Chess", "votes": 2},
    {"type": "counter.add", "id": "deaths", "delta": 12},
):
    store.apply(action)
design = store.library.save({"name": "Win streak", "default_data": {"streak": 4}, "html":
    '<div class="box"><div class="title">Win streak</div><div style="font-size:56px;line-height:1" id="n">0</div>'
    '<div style="font-size:20px;color:var(--red)" id="s">on fire</div></div>'
    '<script>function render(d,k){document.getElementById("n").textContent=d.streak;}</script>'})
store.apply({"type": "custom.show", "template": design["id"], "slot": "top-right"})
if "--bad" in sys.argv:
    # A deliberately poor design, to prove the checks notice: see-through panel, grey text, tiny text, cut-off text.
    bad = store.library.save({"name": "Badly made", "default_data": {}, "html":
        '<div style="background:rgba(0,0,0,.15);padding:10px;width:220px"><div style="color:#8a8a8a;font-size:30px">Faint words</div>'
        '<div style="font-size:11px">tiny words</div><div style="width:80px;overflow:hidden;white-space:nowrap;font-size:24px">This line is far too long to fit</div></div>'
        '<script>function render(d,k){}</script>'})
    store.apply({"type": "custom.show", "template": bad["id"], "slot": "bottom-center"})
if "--ticker" in sys.argv:
    store.apply({"type": "widget.create", "kind": "ticker", "title": "Market ticker", "symbols": ["SPY", "NASDAQ:NVDA", "BTCUSD"]})
    ticker.serve(PORT + 1)
core = Core(store, ObsClient(port=1))
print("ready", flush=True)
uvicorn.run(create_app(core, PORT, tmp / ".env", Config(tmp / "c.json"), use_voice=False), host="127.0.0.1", port=PORT, log_level="warning")
