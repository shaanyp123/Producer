from fastapi.testclient import TestClient

from producer.core import Core
from producer.obs import ObsClient
from producer.server import create_app
from producer.state import Store

PORT = 4747
BASE = f"http://127.0.0.1:{PORT}"


def client(tmp_path):
    core = Core(Store(tmp_path / "s.json"), ObsClient(port=1))
    from producer.config import Config
    return TestClient(create_app(core, PORT, tmp_path / ".env", Config(tmp_path / "config.json"), use_voice=False), base_url=BASE, headers={"Origin": BASE})


def test_panel_action_reaches_overlay(tmp_path):
    c = client(tmp_path)
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as overlay:
        assert overlay.receive_json()["widgets"] == []
        r = c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
        assert r.status_code == 200
        widgets = overlay.receive_json()["widgets"]
        assert widgets[0]["title"] == "Deaths"
        c.post("/api/action", json={"type": "counter.add", "id": widgets[0]["id"], "delta": 1})
        assert overlay.receive_json()["widgets"][0]["items"][0]["value"] == 1


def test_overlay_never_gets_the_log(tmp_path):
    c = client(tmp_path)
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as overlay:
        message = overlay.receive_json()
        assert set(message) == {"type", "widgets", "build", "theme"}
        assert len(message["theme"]) == 6 and all(len(v) == 7 and v.startswith("#") for v in message["theme"].values())   # six colour codes, nothing else


def test_other_websites_cannot_send_commands(tmp_path):
    c = client(tmp_path)
    action = {"type": "widget.create", "kind": "counter", "title": "Deaths"}
    assert c.post("/api/action", json=action, headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/action", json=action, headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/api/action", json=action, headers={"Origin": BASE}).status_code == 200


def stranger(tmp_path):
    """A caller that does not say which page it comes from, the way our own pages always do."""
    core = Core(Store(tmp_path / "s.json"), ObsClient(port=1))
    from producer.config import Config
    return TestClient(create_app(core, PORT, tmp_path / ".env", Config(tmp_path / "config.json"), use_voice=False), base_url=BASE)


def test_a_command_must_say_which_page_it_comes_from(tmp_path):
    import json

    action = {"type": "widget.create", "kind": "counter", "title": "Deaths"}
    c = stranger(tmp_path)
    assert c.post("/api/action", json=action).status_code == 403                             # no Origin at all
    assert c.post("/api/action", json=action, headers={"Origin": "null"}).status_code == 403  # a sandboxed frame or a file
    # A form on another page can only send plain text or form data, never JSON.
    for kind in ("text/plain", "application/x-www-form-urlencoded"):
        r = c.post("/api/action", content=json.dumps(action), headers={"Origin": BASE, "Content-Type": kind})
        assert r.status_code == 403
    assert c.post("/api/confirm", json={"id": "x", "accept": True}).status_code == 403        # the stream Confirm click too
    assert c.post("/api/action", json=action, headers={"Origin": BASE}).status_code == 200
    assert c.post("/api/action", json=action, headers={"Origin": f"http://localhost:{PORT}", "Host": f"localhost:{PORT}"}).status_code == 200


def test_live_connections_must_say_which_page_they_come_from(tmp_path):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    c = stranger(tmp_path)
    for path in ("/ws/panel", "/ws/overlay"):
        for headers in ({"Host": f"127.0.0.1:{PORT}"}, {"Host": f"127.0.0.1:{PORT}", "Origin": "null"}):
            with pytest.raises(WebSocketDisconnect):
                with c.websocket_connect(path, headers=headers) as ws:
                    ws.receive_json()


def test_pages_open_normally_and_carry_the_frame_lock(tmp_path):
    c = stranger(tmp_path)                       # typing the address, or an OBS source, sends no Origin
    for path in ("/panel", "/overlay", "/static/frame.js"):
        r = c.get(path)
        assert r.status_code == 200
        policy = r.headers["content-security-policy"]
        # No frame may load an address (so a widget can't send itself anywhere), and no page may sit inside another.
        # No page may frame an address, with one exception: the overlay may frame the market ticker's own local page.
        allowed = f"frame-src http://127.0.0.1:{PORT + 1};" if "overlay" in str(path) else "frame-src 'none'"
        assert allowed in policy and "frame-ancestors 'none'" in policy and policy.count("http") == (1 if "overlay" in str(path) else 0)
    assert c.get("/panel", headers={"Origin": "https://evil.example"}).status_code == 403


def test_bad_request_gets_a_plain_message(tmp_path):
    r = client(tmp_path).post("/api/action", json={"type": "undo"})
    assert r.status_code == 400 and r.json()["error"] == "Nothing to undo."


def test_other_websites_cannot_open_live_connections(tmp_path):
    import pytest
    from starlette.websockets import WebSocketDisconnect

    c = client(tmp_path)
    for headers in ({"Host": "evil.example"}, {"Host": f"127.0.0.1:{PORT}", "Origin": "https://evil.example"}):
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/panel", headers=headers) as ws:
                ws.receive_json()


def test_obs_password_is_saved_to_env_and_never_sent_back(tmp_path, monkeypatch):
    monkeypatch.delenv("OBS_WEBSOCKET_PASSWORD", raising=False)
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=keep-me\nOBS_WEBSOCKET_PASSWORD=\n")
    c = client(tmp_path)
    assert c.post("/api/obs-password", json={"password": ""}).status_code == 400
    assert c.post("/api/obs-password", json={"password": "hunter2"}).status_code == 200
    assert (tmp_path / ".env").read_text() == "ANTHROPIC_API_KEY=keep-me\nOBS_WEBSOCKET_PASSWORD=hunter2\n"
    with c.websocket_connect("/ws/panel", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as panel:
        assert "hunter2" not in panel.receive_text()


def test_confirm_route_refuses_unknown_ids(tmp_path):
    assert client(tmp_path).post("/api/confirm", json={"id": "x", "accept": True}).status_code == 400


def test_typed_request_without_key_gives_a_plain_message(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    c = client(tmp_path)
    r = c.post("/api/say", json={"text": "add a timer"})
    assert r.status_code == 200 and "API key" in r.json()["did"]
    assert c.post("/api/say", json={"text": "  "}).status_code == 400


def test_api_key_is_saved_and_never_sent_to_any_page(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    c = client(tmp_path)
    secret = "sk-ant-test-" + "a" * 40
    assert c.post("/api/api-key", json={"key": "short"}).status_code == 400
    assert c.post("/api/api-key", json={"key": secret}).status_code == 200
    assert f"ANTHROPIC_API_KEY={secret}" in (tmp_path / ".env").read_text()
    host = {"Host": f"127.0.0.1:{PORT}", "Origin": BASE}
    with c.websocket_connect("/ws/panel", headers=host) as panel, c.websocket_connect("/ws/overlay", headers=host) as overlay:
        panel_text = panel.receive_text()
        assert secret not in panel_text and '"has_key":true' in panel_text.replace(" ", "")
        assert secret not in overlay.receive_text()


def test_voice_settings_route(tmp_path):
    c = client(tmp_path)
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
    assert c.post("/api/voice", json={"op": "set_counter_key", "id": "deaths", "item": 0}).status_code == 200
    assert c.post("/api/voice", json={"op": "set_counter_key", "id": "deaths", "item": 9}).status_code == 400
    assert c.post("/api/voice", json={"op": "cancel"}).status_code == 200
    assert c.post("/api/voice", json={"op": "nope"}).status_code == 400


def test_waiting_widget_is_approved_or_discarded_only_from_the_panel(tmp_path):
    c = client(tmp_path)
    store = c.app.state.parts["brain"].core.store
    design = {"name": "Win Streak", "description": "d", "html": "<script>function render(d){}</script>",
              "default_data": {"streak": 0}, "data_notes": "n", "pending": True}
    store.library.save(design)
    assert c.post("/api/option", json={"name": "approve_new_widgets", "on": True}).status_code == 200
    assert c.app.state.parts["brain"].needs_approval() is True
    assert c.post("/api/action", json={"type": "custom.show", "template": "win-streak"}).status_code == 400
    assert c.post("/api/widget-preview", json={"id": "win-streak"}).json()["data"] == {"streak": 0}
    evil = {"Origin": "https://evil.example"}
    assert c.post("/api/widget-approval", json={"id": "win-streak", "accept": True}, headers=evil).status_code == 403
    assert c.post("/api/widget-approval", json={"id": "win-streak", "accept": True}).status_code == 200
    assert store.find("win streak")["kind"] == "custom" and not store.library.view()[0]["pending"]
    assert c.post("/api/widget-preview", json={"id": "win-streak"}).status_code == 400     # only while waiting
    store.library.save({**design, "name": "Other"})
    assert c.post("/api/widget-approval", json={"id": "other", "accept": False}).status_code == 200
    assert "other" not in store.library.items


def test_update_route(tmp_path):
    from producer.updater import Updater
    core = Core(Store(tmp_path / "s.json"), ObsClient(port=1))
    from producer.config import Config
    restarts = []
    up = Updater(tmp_path, lambda: restarts.append(1), fetch=lambda url, accept=None: b"c" * 40)
    c = TestClient(create_app(core, PORT, tmp_path / ".env", Config(), use_voice=False, updater=up), base_url=BASE, headers={"Origin": BASE})
    assert c.post("/api/update", json={"op": "check"}).status_code == 200
    assert core.panel_view()["update"]["status"] == "available"
    assert c.post("/api/update", json={"op": "install"}).status_code == 400    # the fake download isn't a ZIP
    assert not restarts


def test_discord_token_is_saved_privately(tmp_path, monkeypatch):
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    c = client(tmp_path)
    core = c.app.state.parts["brain"].core
    assert core.panel_view()["discord"]["token_saved"] is False
    assert c.post("/api/discord-token", json={"token": "hello"}).status_code == 400
    token = "M" * 26 + ".Gabcd." + "x" * 38
    assert c.post("/api/discord-token", json={"token": token}).status_code == 200
    assert f"DISCORD_BOT_TOKEN={token}" in (tmp_path / ".env").read_text()
    import json
    assert token not in json.dumps(core.panel_view()) and token not in json.dumps(core.store.overlay_view())
    assert core.panel_view()["discord"]["token_saved"] is True
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)


def test_soundboard_clip_adds_to_fed_counters_only(tmp_path):
    import asyncio
    c = client(tmp_path)
    core = c.app.state.parts["brain"].core
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Soundboard", "feed": "soundboard"})
    c.post("/api/action", json={"type": "widget.create", "kind": "counter", "title": "Deaths"})
    c.post("/api/action", json={"type": "widget.create", "kind": "talking", "title": "Voice"})
    asyncio.run(c.app.state.parts["discord"].on_clip())
    assert core.store.find("soundboard")["items"][0]["value"] == 1 and core.store.find("deaths")["items"][0]["value"] == 0
    assert c.post("/api/discord", json={"op": "noise", "level": "high"}).status_code == 200
    assert c.post("/api/discord", json={"op": "noise", "level": "silly"}).status_code == 400
    assert c.post("/api/discord", json={"op": "reset_talk_time"}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_approving_a_new_look_swaps_it_in(tmp_path):
    c = client(tmp_path)
    store = c.app.state.parts["brain"].core.store
    base = {"name": "Win Streak", "description": "d", "html": "<b>old</b><script>function render(d){}</script>", "default_data": {"streak": 0}, "data_notes": "n"}
    store.library.save(base)
    c.post("/api/action", json={"type": "custom.show", "template": "win-streak"})
    c.post("/api/action", json={"type": "custom.data", "id": "win streak", "data": {"streak": 5}})
    store.library.save({**base, "name": "Win Streak new look", "html": "<b>new</b><script>function render(d){}</script>", "pending": True, "replaces": "win-streak"})
    assert c.post("/api/widget-approval", json={"id": "win-streak-new-look", "accept": True}).status_code == 200
    assert list(store.library.items) == ["win-streak"] and "new" in store.overlay_view()["widgets"][0]["html"]
    assert store.find("win streak")["data"] == {"streak": 5}
    c.post("/api/action", json={"type": "undo"})
    assert "old" in store.overlay_view()["widgets"][0]["html"]
