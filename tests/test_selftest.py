"""The self-test: the PC checks itself, and the real Claude is tried against a throwaway Producer."""
import asyncio

from producer.brain import Brain
from producer.config import Config
from producer.core import Core
from producer.obs import ObsClient
from producer.selftest import CASES, PracticeCore, SelfTest, check_claude, check_pc
from producer.state import Store

from test_brain import FakeClaude, reply, text, tool

# What a well-behaved Claude answers to each practice request, in order.
GOOD = [
    [reply(tool("counter_create", title="Kills", position="top-right"), tool("counter_change", counter="Kills", amount=2))],
    [reply(tool("routine", when="scene_is", scene="BRB", steps=[{"do": "mute", "target": "mic"}]))],
    [reply(tool("custom_widget_adjust", widget="Win streak", knob="Flame size", value="bigger"))],
    [reply(tool("theme", preset="gold"))],
    [reply(tool("reminder", in_minutes=10, about="check the bracket"))],
    [reply(tool("chat_message", from_name="Dave"))],
    [reply(tool("market_ticker", symbols=["SPY", "NVDA"]))],
    [reply(tool("obs_request_stream", live=True))],
    [reply(tool("clip_that", note="rampage"))],
    [reply(text("How about Midas Touch?"), stop="end_turn")],
]
BAD = [
    [reply(tool("counter_create", title="Kills"))],                                     # did one of three
    [reply(tool("obs_set_muted", input="Mic", muted=True))],                            # muted now instead of making a routine
    [reply(tool("custom_widget_restyle", widget="Win streak", change="bigger flame"))], # ordered a redesign
    [reply(text("Sure!"), stop="end_turn")],
    [reply(tool("reminder", in_minutes=1, about="check the bracket"))],
    [reply(tool("note_show", text="Dave"))],
    [reply(tool("market_ticker", symbols=["SPY"]))],
    [reply(tool("obs_request_stream", live=True), tool("obs_switch_scene", scene="Gaming"))],
    [reply(tool("clip_that"))],
    [reply(tool("counter_create", title="Names"))],
]


class Scripted:
    """Hands each practice Brain the next scripted Claude."""

    def __init__(self, scripts):
        self.scripts = list(scripts)
        self.brains = []

    def make(self, practice):
        brain = Brain(practice)
        self.brains.append(brain)
        return brain

    def client(self):
        owner = self

        class Client:
            @property
            def messages(self):
                return owner.current.messages

            def with_options(self, **_):
                return self
        return Client()


def run_cases(scripts):
    async def go():
        fakes = [FakeClaude(*script) for script in scripts]
        index = [0]

        def make(practice):
            brain = Brain(practice)
            brain._fake = fakes[index[0]]
            index[0] += 1
            return brain

        class Router:
            """One client object for the whole run; each request goes to that case's scripted Claude."""
            @property
            def messages(self):
                return fakes[index[0] - 1]

        from producer.costs import Costs
        return await check_claude(Router(), Costs(), make)
    return asyncio.run(go())


def test_a_claude_that_does_the_right_thing_passes_every_practice_request():
    rows = run_cases(GOOD)
    assert len(rows) == len(CASES) == 10
    assert [r["state"] for r in rows] == ["yes"] * 10, [(r["what"], r["note"]) for r in rows if r["state"] != "yes"]


def test_each_kind_of_wrong_answer_is_caught_and_explained():
    rows = run_cases(BAD)
    assert [r["state"] for r in rows] == ["no"] * 10, [(r["what"], r["state"]) for r in rows]
    notes = " | ".join(r["note"] for r in rows)
    assert "shows 0 (should be 2) at top-left (should be top-right)" in notes
    assert "no routine was made: obs.mute" in notes
    assert "it ordered a redesign instead of turning the knob" in notes
    assert "ticker shows ['SPY']" in notes and "it did something: widget.create" in notes


def test_practice_requests_touch_nothing_real_and_no_key_means_skipped():
    async def go():
        practice = PracticeCore()
        assert await practice.execute({"type": "obs.scene", "scene": "BRB"}) == "Done"       # written down, not done
        assert await practice.execute({"type": "obs.stream", "active": True}) == "Done" and practice.pending is None
        assert practice.asked == [{"type": "obs.scene", "scene": "BRB"}, {"type": "obs.stream", "active": True}]
        rows = await check_claude(None, None, Brain)
        assert rows[0]["state"] == "unknown" and "No API key" in rows[0]["note"]
    asyncio.run(go())
    real = Core(Store(), ObsClient(port=1))
    rows = run_cases(GOOD)
    assert real.store.widgets == {} and real.store.theme is None


def test_the_pc_part_says_yes_no_or_cant_tell(tmp_path, monkeypatch):
    import producer.selftest as selftest_module
    monkeypatch.setattr(selftest_module, "TICKER_WAIT", 0.5)

    async def go():
        core = Core(Store(), ObsClient(port=1))
        root = tmp_path
        parts = {"overlays": lambda: 0, "brain": type("B", (), {"client": None, "problem": "Add your Anthropic API key."})()}
        rows = {r["what"]: r for r in await check_pc(core, root, 59000, parts)}
        assert rows["Start-up and undo files are in place"]["state"] == "no"
        assert rows["OBS is connected"]["state"] == "no" and rows["The overlay is open in OBS"]["state"] == "no"
        assert rows["The ticker's own page is being served"]["state"] == "no"
        assert rows["TradingView's ticker loads in OBS"]["state"] == "unknown" and "no browser" in rows["TradingView's ticker loads in OBS"]["note"]
        assert rows["An Anthropic API key is saved"]["state"] == "no"
        assert "The replay buffer is switched on in OBS" not in rows            # not asked when OBS isn't there
        (root / "rollback.py").write_text("x")
        (root / "start.bat").write_text("python rollback.py")
        from producer import ticker
        server = ticker.serve(0)
        try:
            parts["overlays"] = lambda: 1
            rows = {r["what"]: r for r in await check_pc(core, root, server.server_address[1] - 1, parts)}
        finally:
            server.shutdown()
        assert rows["Start-up and undo files are in place"]["state"] == "yes" and rows["The overlay is open in OBS"]["state"] == "yes"
        assert rows["The ticker's own page is being served"]["state"] == "yes"
        assert rows["TradingView's ticker loads in OBS"]["state"] == "unknown" and "didn't answer" in rows["TradingView's ticker loads in OBS"]["note"]
        assert core.store.ticker_probe == 0 and "ticker_probe" not in core.store.overlay_view()      # the request is withdrawn afterwards

        # The overlay's browser answers: its yes or no is what gets reported, matched to this run only.
        for loaded, expected in ((True, "yes"), (False, "no")):
            async def overlay_answers():
                for _ in range(40):
                    await asyncio.sleep(0.01)
                    number = core.store.overlay_view().get("ticker_probe")
                    if number:
                        core.store.measure('{"type": "ticker", "loaded": true, "probe": 12345}')          # an old answer: ignored
                        core.store.measure('{"type": "ticker", "loaded": %s, "probe": %d}' % (str(loaded).lower(), number))
                        return
            answering = asyncio.create_task(overlay_answers())
            server = ticker.serve(0)
            try:
                rows = {r["what"]: r for r in await check_pc(core, root, server.server_address[1] - 1, parts)}
            finally:
                server.shutdown()
            await answering
            assert rows["TradingView's ticker loads in OBS"]["state"] == expected
        for junk in ('{"type": "ticker", "loaded": "yes", "probe": 1}', '{"type": "ticker", "loaded": true}', '{"type": "ticker", "loaded": true, "probe": "x", "cmd": "undo"}'):
            core.store.ticker_report = None
            core.store.measure(junk)
            assert core.store.ticker_report is None                    # only a plain yes/no with a number is read
        assert all(str(tmp_path) not in r["note"] for r in rows.values())        # no folder names in the results
    asyncio.run(go())


def test_the_results_go_into_the_diagnostics_report():
    from producer.diagnostics import report
    text_out = report({"selftest": {"rows": [{"what": "OBS is connected", "state": "no", "note": "Open OBS."},
                                             {"what": "Claude: A theme change", "state": "yes", "note": ""}], "when": 1_800_000_000, "with_claude": True}}, [])
    assert "FAIL OBS is connected  (Open OBS.)" in text_out and "OK   Claude: A theme change" in text_out and "with Claude" in text_out
    assert "Self-test: not run yet" in report({}, [])


def test_the_whole_run_from_the_panel_route(tmp_path):
    from test_server import client
    c = client(tmp_path)
    answer = c.post("/api/selftest", json={"claude": False})
    assert answer.status_code == 200 and answer.json()["did"].startswith("Self-test: ")
    assert "Self-test (" in c.post("/api/diagnostics", json={}).json()["text"]
