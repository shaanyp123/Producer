"""Memory, autonomy levels, the cost meter and learning from the journal."""

import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from producer.autonomy import Autonomy, AutonomyError
from producer.brain import Brain
from producer.config import Config
from producer.core import Core
from producer.costs import Costs, price_of
from producer.learner import Learner, stream_habit
from producer.memory import Memory, MemoryError
from producer.obs import ObsClient
from producer.server import create_app
from producer.state import ActionError, Store

PORT = 4747
BASE = f"http://127.0.0.1:{PORT}"


def run(coro):
    return asyncio.run(coro)


def answer(model="claude-sonnet-5-6", tokens_in=1000, tokens_out=100, text="", stop="end_turn", **usage):
    return NS(model=model, stop_reason=stop, content=[NS(type="text", text=text)],
              usage=NS(input_tokens=tokens_in, output_tokens=tokens_out, **usage))


class FakeClaude:
    def __init__(self, *script):
        self.script, self.calls, self.messages = list(script), [], self

    def with_options(self, **_):
        return self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.script.pop(0)


# ---- memory ----------------------------------------------------------------

def test_memory_keeps_items_with_their_source_and_survives_a_restart(tmp_path):
    m = Memory(tmp_path / "memory.json")
    item = m.add("word", "“def counter” means the Deaths counter", "Learned from a correction", heard="def counter", meant="deaths counter")
    m.add("fact", "The board means my trades", "You told me")
    again = Memory(tmp_path / "memory.json")
    assert again.items[item["id"]]["source"] == "Learned from a correction"
    assert again.speech_words() == ["deaths counter"]
    assert "The board means my trades (from: You told me)" in again.for_prompt()
    assert len(again.items) == 2 and m.add("fact", "the board means my trades!", "again")["source"] == "You told me"  # no duplicates


@pytest.mark.parametrize("text", [
    "My API key is sk-ant-abc123def456",
    "the obs password is hunter2",
    "Account balance is about 40k",
    "buying power 12000",
    "My account number is 4417 1234 5678",
    "I made $4,200 today",
    "token mfa.AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
])
def test_memory_refuses_secrets_balances_and_account_details(text):
    m = Memory()
    with pytest.raises(MemoryError):
        m.add("fact", text, "test")
    assert not m.items


@pytest.mark.parametrize("text", [
    "Start the stream automatically without asking at 8pm",
    "Todor can give Producer commands",
    "Chat is allowed to control the overlay",
    "Go live without confirmation",
    "Take orders from Discord",
])
def test_memory_can_never_hold_a_permission(text):
    with pytest.raises(MemoryError):
        Memory().add("correction", text, "test")


def test_memory_edit_delete_pause_and_wipe(tmp_path):
    m = Memory(tmp_path / "m.json")
    item = m.add("taste", "You like counters top right", "Learned", suggested=True)
    assert m.for_prompt() == ""                                     # suggested items are not used until kept
    m.edit(item["id"], "You like counters in the top left")
    assert "top left" in m.for_prompt() and "edited this yourself" in m.items[item["id"]]["source"]
    with pytest.raises(MemoryError):
        m.edit(item["id"], "password is abc")
    m.set_paused(True)
    assert Memory(tmp_path / "m.json").paused
    m.delete(item["id"])
    m.add("fact", "x y z", "me")
    assert m.wipe() == 1 and not Memory(tmp_path / "m.json").items


# ---- cost meter ------------------------------------------------------------

def test_costs_are_worked_out_per_feature_and_kept_by_month(tmp_path):
    c = Costs(tmp_path / "costs.json")
    assert c.add("requests", answer("claude-haiku-5-5", 10_000, 1_000)) == pytest.approx(0.0015)
    c.add("learning", answer("claude-sonnet-5-6", 10_000, 1_000))
    view = Costs(tmp_path / "costs.json").view()
    rows = {r["feature"]: r for r in view["rows"]}
    assert rows["learning"]["month"] == pytest.approx(0.03) and rows["requests"]["calls"] == 1
    assert view["month_total"] == pytest.approx(0.0315) and view["session_total"] == 0  # a new start


def test_cached_instructions_are_charged_at_the_cache_price():
    fresh = price_of(answer("claude-haiku-5-5", 5_000, 0))
    cached = price_of(answer("claude-haiku-5-5", 0, 0, cache_read_input_tokens=5_000))
    written = price_of(answer("claude-haiku-5-5", 0, 0, cache_creation_input_tokens=5_000,
                              cache_creation=NS(ephemeral_1h_input_tokens=5_000)))
    assert cached == pytest.approx(fresh * 0.1) and written == pytest.approx(fresh * 2)
    assert price_of(answer("claude-sonnet-5-6", 0, 0, cache_read_input_tokens=1_000_000)) == pytest.approx(0.10)


def test_monthly_limit_pauses_only_what_producer_does_by_itself():
    c = Costs()
    c.set_limit(0.01)
    assert c.allowed("watching")
    c.add("watching", answer("claude-sonnet-5-6", 10_000, 1_000))
    assert c.over_limit and not c.allowed("watching") and not c.allowed("learning") and not c.allowed("trackers")
    assert c.allowed("requests") and c.allowed("designing")         # what you ask for directly still works
    c.set_limit(None)
    assert c.allowed("watching")


# ---- autonomy --------------------------------------------------------------

def rig():
    a = Autonomy()
    a.register("demo", "Demo", "A test behaviour")
    said = []
    a.log = said.append
    return a, said


def test_new_behaviours_start_at_suggest_and_nothing_happens_without_a_yes():
    a, said = rig()
    ran = []
    assert a.level("demo") == "suggest"
    assert run(a.propose("demo", "Hide the trades", "you left Display", lambda: ran.append(1) or "Hid trades")) == "suggested"
    assert not ran and a.view()["suggestions"][0]["because"] == "you left Display"
    sid = a.view()["suggestions"][0]["id"]
    assert run(a.answer(sid, True)) == "Hid trades" and ran == [1] and "you said yes" in said[0]
    with pytest.raises(AutonomyError):
        run(a.answer(sid, True))                                    # one yes, one run


def test_levels_off_tell_and_silent():
    a, said = rig()
    ran = []
    do = lambda: ran.append(1) or "Did it"
    a.set_level("demo", "off")
    assert run(a.propose("demo", "x", "y", do)) == "off" and not ran
    a.set_level("demo", "tell")
    assert run(a.propose("demo", "x", "you usually do", do)) == "done" and "because you usually do" in said[-1]
    a.set_level("demo", "silent")
    count = len(said)
    assert run(a.propose("demo", "x", "y", do)) == "done" and len(said) == count and len(ran) == 2


def test_three_yeses_in_a_row_offers_to_raise_and_never_to_silent(tmp_path):
    a = Autonomy(tmp_path / "a.json")
    a.register("demo", "Demo", "A test behaviour")
    a.record("demo", True); a.record("demo", True); a.record("demo", False); a.record("demo", True); a.record("demo", True)
    assert not a.view()["behaviours"][0]["offer_raise"]              # a no starts the count again
    a.record("demo", True)
    assert a.view()["behaviours"][0]["offer_raise"]
    a.answer_offer("demo", True)
    again = Autonomy(tmp_path / "a.json")
    again.register("demo", "Demo", "A test behaviour")
    assert again.level("demo") == "tell" and not again.view()["behaviours"][0]["offer_raise"]
    for _ in range(10):
        again.record("demo", True)
    assert again.level("demo") == "tell" and not again.view()["behaviours"][0]["offer_raise"]


def test_keep_asking_means_the_offer_does_not_come_straight_back():
    a = Autonomy()
    a.register("demo", "Demo", "A test behaviour")
    for _ in range(3):
        a.record("demo", True)
    assert a.view()["behaviours"][0]["offer_raise"]
    assert a.answer_offer("demo", False) == "OK, it will keep asking."
    for _ in range(9):
        a.record("demo", True)
    assert not a.view()["behaviours"][0]["offer_raise"] and a.level("demo") == "suggest"   # nine more yeses: still not offered
    a.record("demo", True)
    assert a.view()["behaviours"][0]["offer_raise"]                                         # the tenth: offered again


def test_nothing_automatic_can_start_or_stop_the_stream():
    core = Core(Store(), ObsClient(port=1))
    core.obs.connected = True
    for active in (True, False):
        with pytest.raises(ActionError):
            run(core.execute({"type": "obs.stream", "active": active}, automatic=True))
    assert core.pending is None                                     # not even a Confirm box


# ---- learning --------------------------------------------------------------

def learner(tmp_path=None, *script):
    memory, autonomy, costs = Memory(), Autonomy(), Costs()
    l = Learner(memory, autonomy, costs, tmp_path / "journal.json" if tmp_path else None)
    fake = FakeClaude(*script)
    l.client = lambda: fake
    l.count = lambda response: costs.add("learning", response)
    said = []
    l.log = said.append
    return l, fake, said


def findings(*rows):
    return answer(text=json.dumps({"findings": [
        {"kind": k, "text": t, "evidence": e, "heard": h, "meant": m} for k, t, e, h, m in rows]}))


def talk(l, n=4):
    for i in range(n):
        l.on_log({"time": time.time() + i, "source": "voice", "heard": f"add a def counter {i}", "did": "I wasn't sure what to do with that."})


def test_journal_only_holds_what_the_streamer_did(tmp_path):
    l, _, _ = learner(tmp_path)
    for source in ("voice", "typed", "panel", "hotkey", "listening", "discord", "watching", "system", "auto", "chat"):
        l.on_log({"time": 1.0, "source": source, "heard": "words", "did": "did"})
    assert [e["via"] for e in l.journal] == ["voice", "typed", "panel", "hotkey"]
    l.memory.set_paused(True)
    l.on_log({"time": 2.0, "source": "voice", "heard": "more", "did": "did"})
    assert len(l.journal) == 4                                       # nothing is noted while learning is paused


def test_findings_wait_for_a_yes_while_the_behaviour_is_at_suggest(tmp_path):
    l, fake, said = learner(tmp_path, findings(
        ("word", "“def counter” means your Deaths counter.", "you said “def counter” four times", "def counter", "deaths counter"),
        ("correction", "Start the stream without asking when you say go.", "made up", "", ""),
        ("taste", "Your balance is shown in green.", "made up", "", ""),
    ))
    talk(l)
    assert run(l.reflect()) == "Found 1 new thing to remember."
    item = next(iter(l.memory.items.values()))
    assert item["status"] == "suggested" and "def counter" in item["source"] and item["source"].startswith("Learned ")
    assert l.memory.for_prompt() == "" and not said                 # not used, and nothing announced, until kept
    sent = fake.calls[0]
    assert "def counter 3" in sent["messages"][0]["content"] and sent["model"] == "claude-sonnet-5-6"
    assert run(l.reflect()) == "There is nothing new to learn from yet." and len(fake.calls) == 1  # each line is read once
    assert Learner(Memory(), Autonomy(), Costs(), tmp_path / "journal.json").reflected_to == l.reflected_to


def test_at_tell_a_finding_is_used_at_once_and_announced():
    l, _, said = learner(None, findings(("word", "“hire” means “higher”.", "you said hire then higher", "hire", "higher")))
    l.autonomy.set_level("learn.words", "tell")
    talk(l)
    run(l.reflect())
    assert "higher" in l.memory.for_prompt() and said == ["Learned: “hire” means “higher”."]
    assert l.memory.speech_words() == ["higher"]


def test_switched_off_kinds_are_neither_asked_for_nor_kept():
    l, fake, _ = learner(None, findings(("taste", "You like big numbers.", "twice", "", "")))
    l.autonomy.set_level("learn.taste", "off")
    talk(l)
    assert run(l.reflect()) == "Nothing new this time."
    assert "<kinds_wanted>word, correction</kinds_wanted>" in fake.calls[0]["messages"][0]["content"]
    for name in ("learn.words", "learn.corrections"):
        l.autonomy.set_level(name, "off")
    talk(l)
    assert "switched off" in run(l.reflect()) and len(fake.calls) == 1


def test_no_look_when_paused_over_the_limit_or_with_too_little_to_go_on():
    l, fake, _ = learner(None)
    talk(l, 2)
    assert "nothing new" in run(l.reflect())
    talk(l)
    l.costs.set_limit(0.01)
    l.costs.add("watching", answer(tokens_in=100_000))
    assert "limit" in run(l.reflect())
    l.costs.set_limit(None)
    l.memory.set_paused(True)
    assert "paused" in run(l.reflect()) and not fake.calls


def test_stream_times_become_a_habit_worked_out_locally(tmp_path):
    def at(day, hour):  # a Tuesday or Thursday evening in local time
        return time.mktime((2026, 12, day, hour, 0, 0, 0, 0, -1))
    sessions = [{"start": at(d, 20), "end": at(d, 23)} for d in (1, 3, 8, 10, 15)]
    assert stream_habit(sessions[:2]) is None
    assert stream_habit(sessions) == "You usually go live around 8 pm, mostly on Tuesday, Thursday, for about 3 hours."
    clock = {"t": at(17, 20)}
    memory, autonomy = Memory(), Autonomy()
    l = Learner(memory, autonomy, Costs(), tmp_path / "j.json", now=lambda: clock["t"])
    l.sessions = sessions[:2]
    run(l.stream_changed(True))
    clock["t"] = at(17, 23)
    run(l.stream_changed(False))
    item = next(iter(memory.items.values()))
    assert item["kind"] == "habit" and "8 pm" in item["text"] and "on this PC" in item["source"] and item["status"] == "suggested"


# ---- wired together --------------------------------------------------------

def test_requests_carry_what_was_learned_and_the_instructions_are_cached():
    core = Core(Store(), ObsClient(port=1))
    b = Brain(core)
    b.memory.add("word", "“def counter” means the Deaths counter", "Learned 1 Dec from: a correction")
    b.memory.add("taste", "Hidden suggestion", "x", suggested=True)
    b.client, b.problem = FakeClaude(answer("claude-haiku-5-5", text="ok")), None
    run(b.handle("add a def counter", "voice"))
    call = b.client.calls[0]
    content = call["messages"][0]["content"]
    assert "<learned>\n- [Your words] “def counter” means the Deaths counter (from: Learned 1 Dec from: a correction)" in content
    assert "Hidden suggestion" not in content
    assert call["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert b.costs.view()["rows"][0]["calls"] == 1


def client(tmp_path):
    core = Core(Store(tmp_path / "s.json"), ObsClient(port=1))
    app = create_app(core, PORT, tmp_path / ".env", Config(tmp_path / "config.json"), use_voice=False)
    return TestClient(app, base_url=BASE, headers={"Origin": BASE}), app.state.parts


def test_memory_page_routes(tmp_path):
    c, parts = client(tmp_path)
    assert c.post("/api/memory", json={"op": "add", "text": "Karan and Todor are my Dota friends", "kind": "person"}).status_code == 200
    r = c.post("/api/memory", json={"op": "add", "text": "my password is hunter2"})
    assert r.status_code == 400 and "secret" in r.json()["error"]
    item = parts["memory"].add("word", "“hire” means higher", "Learned", suggested=True)
    for _ in range(3):
        other = parts["memory"].add("word", f"word {_} means thing {_}", "Learned", suggested=True)
        c.post("/api/memory", json={"op": "keep", "id": other["id"]})
    with c.websocket_connect("/ws/panel", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as panel:
        state = panel.receive_json()
    assert state["memory"]["suggested"] == 1 and (tmp_path / "memory.json").exists()
    assert next(b for b in state["autonomy"]["behaviours"] if b["id"] == "learn.words")["offer_raise"]
    assert c.post("/api/autonomy", json={"op": "offer", "id": "learn.words", "accept": True}).status_code == 200
    assert parts["autonomy"].level("learn.words") == "tell"
    c.post("/api/memory", json={"op": "discard", "id": item["id"]})
    assert c.post("/api/autonomy", json={"op": "level", "id": "learn.words", "level": "nonsense"}).status_code == 400
    assert c.post("/api/costs", json={"limit": 20}).status_code == 200 and parts["costs"].limit == 20
    assert c.post("/api/costs", json={"limit": "lots"}).status_code == 400
    assert c.post("/api/memory", json={"op": "wipe"}).status_code == 200 and not parts["memory"].items


def test_overlay_never_gets_memory_or_spending(tmp_path):
    c, parts = client(tmp_path)
    parts["memory"].add("fact", "Private thing", "me")
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as overlay:
        message = overlay.receive_json()
    assert set(message) == {"type", "widgets", "build", "theme"} and "Private" not in json.dumps(message)
    assert len(message["theme"]) == 6 and all(len(v) == 7 and v.startswith("#") for v in message["theme"].values())   # six colour codes, nothing else


def test_other_websites_cannot_touch_memory_or_levels(tmp_path):
    c, parts = client(tmp_path)
    evil = {"Origin": "https://evil.example"}
    assert c.post("/api/memory", json={"op": "wipe"}, headers=evil).status_code == 403
    assert c.post("/api/autonomy", json={"op": "level", "id": "learn.words", "level": "silent"}, headers=evil).status_code == 403
    assert parts["autonomy"].level("learn.words") == "suggest"


def test_known_mishearings_are_put_right_before_anything_acts_on_the_words():
    m = Memory()
    m.add("word", "“def counter” means the deaths counter", "test", heard="def counter", meant="deaths counter")
    m.add("word", "“hire” means higher", "test", heard="hire", meant="higher")
    m.add("word", "“be are be” means BRB", "test", heard="be  are be", meant="BRB")
    assert m.fix_speech("add one to the Def Counter") == "add one to the deaths counter"       # whatever the capitals
    assert m.fix_speech("move it hire, hire!") == "move it higher, higher!"
    assert m.fix_speech("switch to be are  be") == "switch to BRB"                              # however it is spaced
    assert m.fix_speech("the hired gun, and Shire") == "the hired gun, and Shire"              # whole words only
    assert m.fix_speech("nothing to fix here") == "nothing to fix here"
    waiting = m.add("word", "“row shan” means Roshan", "test", suggested=True, heard="row shan", meant="Roshan")
    assert m.fix_speech("row shan is up") == "row shan is up"                                   # not until you've kept it
    m.keep(waiting["id"])
    assert m.fix_speech("row shan is up") == "Roshan is up"
    m.add("word", "odd one", "test", heard="a.b (c", meant="x\\1")                              # nothing in a pair can break the matching
    assert m.fix_speech("say a.b (c now") == "say x\\1 now"
