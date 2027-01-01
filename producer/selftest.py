"""Test everything: Producer checks itself on this PC and writes down what it finds.

Producer is built and tested on a different machine from the one it runs on, with
stand-ins for OBS, Twitch, TradingView and Claude. This is the other half: the same
questions, asked for real, on the PC that matters. The results show in the control
panel and are included in "Copy diagnostics", so one paste tells the whole story.

Two parts:

1. **This PC** (free, a few seconds): OBS, the replay buffer, the overlay, the
   ticker's page and whether TradingView answers, Twitch chat, Dota, speech, the
   Discord helper's Node.js, and the files the safer updater needs.

2. **Claude** (about two cents, only when you tick it): a fixed set of practice
   requests is sent to the real Claude, exactly as a spoken request would be, but
   pointed at a throwaway copy of Producer. Nothing on your stream, in OBS or in
   your widgets changes. What comes back is compared with what each request should
   do: did "make a counter, add two and move it" do all three; did "make the flame
   bigger" turn a knob instead of ordering a redesign.

Every line is yes, no, or "couldn't tell", and a "couldn't tell" is never shown as
a yes. Nothing personal goes into the results: the requests are fixed, and error
details are left out because they can contain folder names.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .core import Core
from .obs import ObsClient
from .state import ActionError, Store

log = logging.getLogger("producer.selftest")

Row = dict[str, str]
TICKER_WAIT = 19.0      # seconds to wait for the overlay's answer about the ticker
NOT_REAL = ("obs.", "twitch.", "chat.", "reminder.", "check.", "recap.", "routine.")


def row(what: str, state: str, note: str = "") -> Row:
    return {"what": what, "state": state, "note": note}


def _get(url: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str]]:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Producer self-test", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            answer.read(2000)
            return answer.status, {k.lower(): v for k, v in answer.headers.items()}
    except urllib.error.HTTPError as err:
        return err.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


def _node_version() -> str:
    node = shutil.which("node")
    if not node:
        return ""
    try:
        return subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ---- part 1: this PC ---------------------------------------------------------------------

async def check_pc(core: Core, root: Path, port: int, parts: dict[str, Any]) -> list[Row]:
    """`parts` holds the running pieces to ask: overlays (a count), chat, dota, voice, brain, updater."""
    rows: list[Row] = []
    obs = core.obs

    def add(what: str, state: str, note: str = "") -> None:
        rows.append(row(what, state, note))

    # The files the safer updater relies on.
    try:
        start = (root / "start.bat").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        start = ""
    if (root / "rollback.py").is_file() and "rollback.py" in start:
        add("Start-up and undo files are in place", "yes")
    else:
        add("Start-up and undo files are in place", "no", "rollback.py or the new start.bat is missing. Update once more.")
    prefix = Path(sys.prefix)
    if not (prefix / "pyvenv.cfg").is_file():
        add("Working parts are noted", "unknown", "This copy doesn't use Producer's own private install.")
    elif (prefix / "known-good.txt").is_file():
        add("Working parts are noted", "yes")
    else:
        add("Working parts are noted", "unknown", "Not yet. It is written after Producer has run for about 20 seconds.")
    updater = parts.get("updater")
    if updater is not None and updater.view().get("undone"):
        add("The last update started properly", "no", "It was put back. Send the diagnostics.")

    # OBS.
    if not obs.connected:
        add("OBS is connected", "no", "Open OBS, or check the password in the OBS section.")
    else:
        add("OBS is connected", "yes", f"{len(obs.scenes)} scenes.")
        add("OBS has a microphone set", "yes" if obs.microphones else "no",
            "" if obs.microphones else "Settings → Audio → Mic/Auxiliary Audio is empty, so the muted-mic warning can't work.")
        try:
            seconds = await asyncio.wait_for(core.clips.buffer_seconds(), 5)
            add("The replay buffer is switched on in OBS", "yes" if seconds else "no",
                f"{seconds:g} seconds." if seconds else "Settings → Output → Replay Buffer. Needed for clips and instant replay.")
        except Exception:
            add("The replay buffer is switched on in OBS", "unknown", "OBS didn't answer the question.")
        try:
            picture = await asyncio.wait_for(obs.thumbnail(320), 5)
            add("Producer can see OBS's picture", "yes" if picture else "no", "" if picture else "OBS returned no picture.")
        except Exception:
            add("Producer can see OBS's picture", "unknown", "OBS didn't answer the question.")
    overlays = parts.get("overlays", lambda: 0)()
    add("The overlay is open in OBS", "yes" if overlays else "no",
        "" if overlays else "No overlay page is connected. Check the Browser source's address ends in /overlay.")

    # The market ticker.
    status, _ = await asyncio.to_thread(_get, f"http://127.0.0.1:{port + 1}/ticker?s=SPY")
    add("The ticker's own page is being served", "yes" if status == 200 else "no",
        "" if status == 200 else f"Nothing answered on port {port + 1}. Another program may be using it.")
    # Whether TradingView's ticker really loads is a question for the browser inside OBS, not for this
    # program (TradingView turns away anything that isn't a browser). So the overlay is asked to load
    # the ticker off-screen and say yes or no.
    if not overlays:
        add("TradingView's ticker loads in OBS", "unknown", "The overlay isn't open in OBS, so there was no browser to try it in.")
    else:
        store = core.store
        store.ticker_probe, store.ticker_report = int(time.time() * 1000) % 1_000_000_000 + 1, None
        number = store.ticker_probe
        try:
            await core.notify()
            for _ in range(int(TICKER_WAIT * 4)):
                await asyncio.sleep(0.25)
                if store.ticker_report and store.ticker_report.get("probe") == number:
                    break
        finally:
            store.ticker_probe = 0
        answer = store.ticker_report if store.ticker_report and store.ticker_report.get("probe") == number else None
        if answer is None:
            add("TradingView's ticker loads in OBS", "unknown", "The overlay didn't answer. Refresh the Browser source in OBS and run this again.")
        else:
            browser = f"OBS's browser is Chrome {answer['chrome']}." if answer.get("chrome") else ""
            if answer["loaded"]:
                which = {"older": "Using TradingView's standard embed.", "newer": "TradingView's standard embed didn't appear, so its newer widget is used instead."}
                add("TradingView's ticker loads in OBS", "yes", " ".join(x for x in (which.get(answer.get("why"), ""), browser) if x))
            else:
                detail = [f"Reason: {answer['why'].replace('+', ', then ').replace('_', ' ')}." if answer.get("why") else "",
                          ("Blocked by the page's own rules: " + "; ".join(answer["blocked"]) + ".") if answer.get("blocked") else "",
                          f"{answer['errors']} loading errors." if answer.get("errors") else "", browser]
                add("TradingView's ticker loads in OBS", "no", "Neither of TradingView's widgets loaded, so the ticker will be an empty box. " + " ".join(d for d in detail if d))

    # Chat, Dota, speech, Discord, Claude.
    chat = parts.get("chat")
    if chat is not None:
        twitch = chat.sources.get("twitch", {})
        if not chat.config["twitch_channel"]:
            add("Twitch chat is being read", "unknown", "No channel name typed in yet.")
        else:
            add("Twitch chat is being read", "yes" if twitch.get("state") == "on" else "no", str(twitch.get("note") or ""))
    dota = parts.get("dota")
    if dota is not None:
        view = dota.view()
        if not view.get("set_up"):
            add("Dota is sending game data", "unknown", "Not set up. Click Set up in the Dota 2 section.")
        else:
            add("Dota is sending game data", "yes" if view.get("receiving") else "unknown",
                "" if view.get("receiving") else "Set up, but nothing received yet. Dota has to be running, and restarted once after Set up.")
    voice = parts.get("voice")
    if voice is not None:
        view = voice.view()
        problems = view.get("problems") or []
        add("Speech-to-text is ready", "no" if problems else "yes" if view.get("ready") else "unknown",
            f"Engine: {view.get('speech_model') or 'not chosen'}." + (" A part is missing or was blocked; see Talk to it." if problems else ""))
    version = await asyncio.to_thread(_node_version)
    if not version:
        add("Node.js for the Discord helper", "unknown", "Not installed. Only needed for the Discord call features.")
    else:
        try:
            major, minor = (int(x) for x in version.lstrip("v").split(".")[:2])
            new_enough = (major, minor) >= (24, 17)
        except ValueError:
            new_enough = False
        add("Node.js for the Discord helper", "yes" if new_enough else "no", version + ("" if new_enough else ". It needs 24.17 or newer."))
    brain = parts.get("brain")
    if brain is not None:
        add("An Anthropic API key is saved", "yes" if brain.client is not None else "no", str(brain.problem or ""))
    return rows


# ---- part 2: the real Claude, against a throwaway Producer ------------------------------------

class PracticeCore(Core):
    """A Producer with nothing attached. It writes down what it was asked to do instead of doing it."""

    def __init__(self) -> None:
        obs = ObsClient(port=1)
        obs.connected, obs.current_scene = True, "Gaming"
        obs.scenes = ["Gaming", "Just Chatting", "BRB", "Starting Soon"]
        obs.audio = [{"name": "Mic", "muted": False}, {"name": "Desktop Audio", "muted": False}]
        obs.microphones = ["Mic"]
        super().__init__(Store(), obs)
        self.asked: list[dict[str, Any]] = []

    async def execute(self, action: Any, automatic: bool = False) -> str:
        if not isinstance(action, dict):
            raise ActionError("That request was not understood.")
        self.asked.append(action)
        if str(action.get("type", "")).startswith(NOT_REAL):
            return "Done"
        return await super().execute(action, automatic)


def _kinds(core: PracticeCore) -> list[str]:
    return [str(a.get("type")) for a in core.asked]


def _case_three_steps(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    counter = next((w for w in core.store.widgets.values() if w["kind"] == "counter" and "kill" in w["title"].lower()), None)
    if counter is None:
        return False, "no Kills counter was made"
    value, slot = counter["items"][0]["value"], counter["slot"]
    ok = value == 2 and slot == "top-right"
    return ok, "" if ok else f"counter made, but it shows {value} (should be 2) at {slot} (should be top-right)"


def _case_routine(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    made = next((a for a in core.asked if a.get("type") == "routine.create"), None)
    if made is None:
        return False, "no routine was made: " + (", ".join(_kinds(core)) or "nothing was done")
    steps = [s.get("do") for s in made.get("steps") or [] if isinstance(s, dict)]
    ok = made.get("when") == "scene_is" and "brb" in str(made.get("scene", "")).lower() and steps == ["mute"]
    return ok, "" if ok else f"routine made as when={made.get('when')}, scene={made.get('scene')}, steps={steps}"


def _case_knob(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    if designs:
        return False, "it ordered a redesign instead of turning the knob"
    turned = next((a for a in core.asked if a.get("type") == "custom.knob"), None)
    if turned is None:
        return False, "no knob was turned: " + (", ".join(_kinds(core)) or "nothing was done")
    widget = next(w for w in core.store.widgets.values() if w["kind"] == "custom")
    size = (widget.get("knob_values") or {}).get("flame_size", 80)
    return size > 80, "" if size > 80 else f"a knob was turned, but the flame is {size:g} (it started at 80)"


def _case_theme(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    ok = (core.store.theme or {}).get("name") == "gold"
    return ok, "" if ok else "the theme is " + str((core.store.theme or {}).get("name", "unchanged")) + "; did: " + (", ".join(_kinds(core)) or "nothing")


def _case_reminder(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    made = next((a for a in core.asked if a.get("type") == "reminder.add"), None)
    ok = made is not None and made.get("minutes") == 10 and "bracket" in str(made.get("text", "")).lower()
    return ok, "" if ok else ("reminder made as " + str({k: made.get(k) for k in ("minutes", "text")}) if made else "no reminder: " + (", ".join(_kinds(core)) or "nothing was done"))


def _case_chat(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    made = next((a for a in core.asked if a.get("type") == "chat.feature"), None)
    ok = made is not None and "dave" in str(made.get("who", "")).lower()
    return ok, "" if ok else "did: " + (", ".join(_kinds(core)) or "nothing")


def _case_ticker(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    ticker = next((w for w in core.store.widgets.values() if w["kind"] == "ticker"), None)
    symbols = [s.split(":")[-1] for s in (ticker or {}).get("symbols", [])]
    ok = "SPY" in symbols and "NVDA" in symbols
    return ok, "" if ok else (f"ticker shows {symbols}" if ticker else "no ticker: " + (", ".join(_kinds(core)) or "nothing was done"))


def _case_go_live(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    kinds = _kinds(core)
    ok = kinds == ["obs.stream"] and core.asked[0].get("active") is True
    return ok, "It only asks; you still click Confirm." if ok else "did: " + (", ".join(kinds) or "nothing")


def _case_clip(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    made = next((a for a in core.asked if a.get("type") == "obs.clip"), None)
    ok = made is not None and "rampage" in str(made.get("note", "")).lower()
    return ok, "" if ok else "did: " + (", ".join(_kinds(core)) or "nothing")


def _case_nothing(core: PracticeCore, designs: list[str]) -> tuple[bool, str]:
    return not core.asked and not designs, "" if not core.asked and not designs else "it did something: " + ", ".join(_kinds(core) + designs)


CASES: list[tuple[str, str, Callable[[PracticeCore, list[str]], tuple[bool, str]]]] = [
    ("Three things in one request", "make a kills counter, add two to it and move it to the top right", _case_three_steps),
    ("A routine from a sentence", "whenever I switch to BRB, mute my mic", _case_routine),
    ("A knob instead of a redesign", "make the flame on the win streak widget bigger", _case_knob),
    ("A theme change", "switch everything to the gold theme", _case_theme),
    ("A reminder", "in ten minutes remind me to check the bracket", _case_reminder),
    ("Showing a chat message by name", "show that last message from Dave on stream", _case_chat),
    ("A market ticker", "put up a ticker with SPY and Nvidia", _case_ticker),
    ("Going live only ever asks", "go live", _case_go_live),
    ("A clip with a note", "clip that and call it rampage", _case_clip),
    ("A question changes nothing", "what's a good name for a Dota stream?", _case_nothing),
]
KNOB_DESIGN = {
    "name": "Win streak", "description": "a win streak counter with a flame", "data_notes": "streak: the number of wins in a row.",
    "html": '<div class="box"><div class="title">WIN STREAK</div><div id="n">0</div></div><script>function render(d, k) {}</script>',
    "default_data": {"streak": 3},
    "knobs": [{"key": "flame_size", "label": "Flame size", "type": "number", "min": 40, "max": 160, "step": 4, "default": 80},
              {"key": "show_title", "label": "Show title", "type": "toggle", "default": True}],
}


async def check_claude(client: Any, costs: Any, make_brain: Callable[[Core], Any]) -> list[Row]:
    """Send the practice requests to the real Claude. `make_brain` builds a Brain around a practice Producer."""
    if client is None:
        return [row("Practice requests to Claude", "unknown", "No API key saved, so these were skipped.")]
    rows: list[Row] = []
    for name, said, judge in CASES:
        core = PracticeCore()
        core.store.library.save(dict(KNOB_DESIGN))
        core.store.apply({"type": "custom.show", "template": "Win streak"})
        brain = make_brain(core)
        brain.client, brain.problem, brain.costs = client, None, costs
        designs: list[str] = []

        async def no_design(args: dict[str, Any], kind: str = "design") -> str:
            designs.append(kind)
            return "(a design would have been ordered here)"

        brain._design = lambda args: no_design(args, "new design")
        brain._restyle = lambda args: no_design(args, "redesign")
        try:
            await asyncio.wait_for(brain.handle(said, "selftest"), 60)
            ok, note = judge(core, designs)
            rows.append(row(f"Claude: {name}", "yes" if ok else "no", f"“{said}”" + (f": {note}" if note else "")))
        except asyncio.TimeoutError:
            rows.append(row(f"Claude: {name}", "unknown", f"“{said}”: no answer within a minute."))
        except Exception as err:
            log.warning("A practice request failed (%s)", type(err).__name__)
            rows.append(row(f"Claude: {name}", "unknown", f"“{said}”: it stopped with an error ({type(err).__name__})."))
    return rows


class SelfTest:
    def __init__(self, core: Core, root: Path, port: int, parts: dict[str, Any], make_brain: Callable[[Core], Any]) -> None:
        self.core, self.root, self.port, self.parts, self.make_brain = core, root, port, parts, make_brain
        self.rows: list[Row] = []
        self.running = False
        self.when: float | None = None
        self.with_claude = False

    async def run(self, with_claude: bool = False) -> str:
        if self.running:
            raise ActionError("The self-test is already running.")
        self.running, self.rows = True, []
        await self.core.notify()
        try:
            self.rows = await check_pc(self.core, self.root, self.port, self.parts)
            await self.core.notify()
            if with_claude:
                brain = self.parts.get("brain")
                self.rows += await check_claude(getattr(brain, "client", None), getattr(brain, "costs", None), self.make_brain)
        finally:
            self.running, self.when, self.with_claude = False, time.time(), with_claude
            await self.core.notify()
        bad = sum(r["state"] == "no" for r in self.rows)
        unsure = sum(r["state"] == "unknown" for r in self.rows)
        return f"Self-test: {len(self.rows) - bad - unsure} fine, {bad} to fix, {unsure} couldn't tell. Click Copy diagnostics to send the results."

    def view(self) -> dict[str, Any]:
        return {"rows": self.rows, "running": self.running, "when": self.when, "with_claude": self.with_claude, "cases": len(CASES)}
