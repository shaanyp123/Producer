"""Restream (Kick chat) and the Twitch sign-in, against stand-ins for both services."""
import asyncio
import json
import os

import pytest
from websockets.asyncio.server import serve

from producer.brain import tool_to_action
from producer.chat import Chat
from producer.config import Config
from producer.core import Core
from producer.events import Events
from producer.obs import ObsClient
from producer.restream import Restream
from producer.state import ActionError, Store
from producer.twitch import Twitch


class Service:
    """Answers web requests from a script, and remembers what was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def __call__(self, method, url, **how):
        self.asked.append({"method": method, "url": url, **how})
        for index, (match, answer) in enumerate(self.answers):
            if match in f"{method} {url}":
                if not getattr(answer, "keep", False):
                    del self.answers[index]
                return answer
        return 404, {}


class Always(tuple):
    keep = True


def rig(tmp_path, monkeypatch):
    for name in ("RESTREAM_CLIENT_ID", "RESTREAM_CLIENT_SECRET", "RESTREAM_REFRESH_TOKEN", "TWITCH_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    core = Core(Store(), ObsClient(port=1))
    chat = Chat(core, Config(tmp_path / "c.json"), Events())
    core.chat = chat
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=keep-me\n")
    return chat, core, env


# ---- Restream -------------------------------------------------------------------

def test_restream_sign_in_keeps_its_secrets_in_env_and_ignores_a_sign_in_it_did_not_start(tmp_path, monkeypatch):
    async def go():
        chat, core, env = rig(tmp_path, monkeypatch)
        service = Service(("oauth/token", (200, {"access_token": "acc1", "refresh_token": "ref1"})))
        r = Restream(chat, env, 4747, call=service)
        with pytest.raises(ValueError):
            r.sign_in_address()                                        # no app saved yet
        with pytest.raises(ValueError):
            r.save_app("short", "x")
        r.save_app("client-id-12345", "client-secret-67890")
        address = r.sign_in_address()
        assert address.startswith("https://api.restream.io/login?response_type=code&client_id=client-id-12345")
        assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A4747%2Frestream%2Fcallback" in address and "secret" not in address
        state = address.split("state=")[1]
        assert "ignored" in await r.finish_sign_in("code", "someone-elses-state") and service.asked == []
        assert "ignored" in await r.finish_sign_in("code", state)     # the state is used up: a replay is refused too
        state = r.sign_in_address().split("state=")[1]
        assert await r.finish_sign_in("the-code", state) == "Restream is connected. You can close this tab."
        asked = service.asked[0]
        assert asked["basic"] == ("client-id-12345", "client-secret-67890")
        assert asked["form"] == {"grant_type": "authorization_code", "redirect_uri": "http://127.0.0.1:4747/restream/callback", "code": "the-code"}
        saved = env.read_text()
        assert "RESTREAM_REFRESH_TOKEN=ref1" in saved and "RESTREAM_CLIENT_SECRET=client-secret-67890" in saved and "ANTHROPIC_API_KEY=keep-me" in saved
        assert r.view() == {"has_app": True, "signed_in": True, "redirect": "http://127.0.0.1:4747/restream/callback"}   # nothing secret in what the page sees
    asyncio.run(go())


def test_kick_chat_arrives_through_restream_as_data(tmp_path, monkeypatch):
    chat, core, env = rig(tmp_path, monkeypatch)
    r = Restream(chat, env, 4747, call=Service())
    core.store.apply({"type": "widget.create", "kind": "poll", "title": "Next", "options": ["Dota", "Chess"]})

    def event(source, kind, payload):
        r.handle({"action": "event", "timestamp": 1, "payload": {"eventSourceId": source, "eventTypeId": kind, "eventPayload": payload}})

    r.handle({"action": "connection_info", "payload": {"eventSourceId": 29, "status": "connected"}})
    assert chat.sources["kick"]["state"] == "on"
    event(29, 25, {"author": {"id": 7, "username": "kickfan"}, "text": "2", "bot": False})
    event(29, 25, {"author": {"id": 8, "username": "botty"}, "text": "1", "bot": True})          # Restream says it's a bot
    event(29, 26, {"author": {"username": "kind"}, "giftedTo": ["a", "b", "c"]})
    event(29, 26, {"author": {"username": "loyal"}, "subscribedFor": 6})
    event(13, 5, {"author": {"displayName": "yt"}, "text": "1"})                                  # YouTube: not read
    event(2, 4, {"author": {"displayName": "TwitchDave", "id": "1"}, "text": "1", "twitchMessageId": "t1", "firstMessage": True})
    assert [o["votes"] for o in core.store.find("next")["options"]] == [1, 1]
    got = [(m["platform"], m["name"], m["kind"], m["detail"]) for m in chat.messages]
    assert got == [("kick", "kickfan", "message", ""), ("kick", "kind", "gift", "3 gifted"), ("kick", "loyal", "sub", "6 months"),
                   ("twitch", "TwitchDave", "message", "")]
    chat.status("twitch", "on")                                        # once Twitch is being read directly...
    event(2, 4, {"author": {"displayName": "TwitchDave", "id": "1"}, "text": "again", "twitchMessageId": "t2"})
    assert len(chat.messages) == 4                                     # ...Restream's copy of Twitch chat is not used
    r.handle({"action": "connection_info", "payload": {"eventSourceId": 29, "status": "error", "reason": "event_not_started"}})
    assert "once you are live" in chat.sources["kick"]["note"]
    for junk in ({}, {"action": "event"}, {"action": "event", "payload": {"eventPayload": "x"}}, {"action": "heartbeat", "payload": {}}):
        r.handle(junk)


def test_restream_connection_refreshes_its_sign_in_and_asks_again_when_it_is_refused(tmp_path, monkeypatch):
    async def go():
        chat, core, env = rig(tmp_path, monkeypatch)
        got = []

        async def restream_chat(ws):
            got.append(ws.request.path)
            await ws.send(json.dumps({"action": "connection_info", "payload": {"eventSourceId": 29, "status": "connected"}}))
            await ws.send(json.dumps({"action": "event", "payload": {"eventSourceId": 29, "eventTypeId": 25,
                                                                      "eventPayload": {"author": {"id": 1, "username": "kickfan"}, "text": "hello"}}}))
            await asyncio.sleep(0.2)

        server = await serve(restream_chat, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        service = Service(("oauth/token", (200, {"access_token": "acc two", "refresh_token": "ref2"})), ("oauth/token", (400, {"error": {}})))
        r = Restream(chat, env, 4747, call=service, chat_url=f"ws://127.0.0.1:{port}/ws")
        r.save_app("client-id-12345", "client-secret-67890")
        monkeypatch.setenv("RESTREAM_REFRESH_TOKEN", "ref1")
        task = asyncio.create_task(r.run(retry=0.05))
        await asyncio.sleep(0.8)
        task.cancel(); server.close()
        assert got[0] == "/ws?accessToken=acc%20two" and [m["name"] for m in chat.messages] == ["kickfan"]
        assert service.asked[0]["form"] == {"grant_type": "refresh_token", "refresh_token": "ref1"}
        assert service.asked[1]["form"]["refresh_token"] == "ref2"     # the new sign-in was saved and used next time
        assert not r.signed_in() and "sign in again" in chat.sources["kick"]["note"]   # refused: it asks, and stops trying
    asyncio.run(go())


# ---- Twitch -----------------------------------------------------------------------

CLIENT = "abcdefghij0123456789abcdefghij"


def test_twitch_sign_in_with_a_short_code_and_no_secret(tmp_path, monkeypatch):
    async def go():
        chat, core, env = rig(tmp_path, monkeypatch)
        service = Service(
            ("oauth2/device", (200, {"device_code": "dev1", "user_code": "ABCD-EFGH", "verification_uri": "https://www.twitch.tv/activate", "interval": 0, "expires_in": 1800})),
            ("oauth2/token", (400, {"status": 400, "message": "authorization_pending"})),
            ("oauth2/token", (200, {"access_token": "acc1", "refresh_token": "ref1", "expires_in": 14000})),
        )
        t = Twitch(chat, chat.config, env, call=service)
        with pytest.raises(ValueError):
            await t.start_sign_in()                                    # no Client ID yet
        with pytest.raises(ValueError):
            t.save_client_id("has spaces")
        t.save_client_id(CLIENT)
        t.min_wait = 0.01
        code = await t.start_sign_in()
        assert code["code"] == "ABCD-EFGH" and t.view()["code"] == {"code": "ABCD-EFGH", "address": "https://www.twitch.tv/activate"}
        await asyncio.sleep(0.2)
        assert t.signed_in() and t.view()["code"] is None and "TWITCH_REFRESH_TOKEN=ref1" in env.read_text()
        assert service.asked[0]["form"] == {"client_id": CLIENT, "scopes": "moderator:read:followers channel:manage:broadcast clips:edit"}
        assert service.asked[1]["form"]["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code"
        assert not any("secret" in json.dumps(a).lower() for a in service.asked)       # a Public app: no secret anywhere
        assert "ref1" not in json.dumps(t.view()) and "acc1" not in json.dumps(t.view())
        t.sign_out()
        assert not t.signed_in()
    asyncio.run(go())


def signed_in(tmp_path, monkeypatch, *answers):
    chat, core, env = rig(tmp_path, monkeypatch)
    service = Service(*answers, Always(("GET https://api.twitch.tv/helix/users", (200, {"data": [{"id": "777", "display_name": "LilSpatty"}]}))))
    t = Twitch(chat, chat.config, env, call=service)
    t.save_client_id(CLIENT)
    monkeypatch.setenv("TWITCH_REFRESH_TOKEN", "ref1")
    core.twitch = t
    return t, core, chat, env, service


def test_markers_clips_and_the_title_only_when_you_ask(tmp_path, monkeypatch):
    async def go():
        t, core, chat, env, service = signed_in(
            tmp_path, monkeypatch,
            ("oauth2/token", (200, {"access_token": "acc1", "refresh_token": "ref2", "expires_in": 14000})),
            ("POST https://api.twitch.tv/helix/streams/markers", (200, {"data": [{"position_seconds": 3725}]})),
            ("POST https://api.twitch.tv/helix/streams/markers", (404, {})),
            ("POST https://api.twitch.tv/helix/clips", (202, {"data": [{"id": "FunnyClip", "edit_url": "x"}]})),
            ("GET https://api.twitch.tv/helix/games", (200, {"data": [{"id": "29595", "name": "Dota 2"}]})),
            ("PATCH https://api.twitch.tv/helix/channels", (204, {})),
            ("GET https://api.twitch.tv/helix/games", (200, {"data": []})),
        )
        assert await core.run(tool_to_action("twitch_marker", {"note": "rampage"})) == "Added a Twitch stream marker at 1:02:05 (rampage)"
        assert "TWITCH_REFRESH_TOKEN=ref2" in env.read_text()          # each sign-in works once: the new one was saved
        marker = next(a for a in service.asked if "markers" in a["url"])
        assert marker["body"] == {"user_id": "777", "description": "rampage"} and marker["headers"] == {"Authorization": "Bearer acc1", "Client-Id": CLIENT}
        with pytest.raises(ActionError, match="need to be live on Twitch"):
            await core.run(tool_to_action("twitch_marker", {}))
        assert "clips.twitch.tv/FunnyClip" in await core.run(tool_to_action("twitch_clip", {}))
        did = await core.run(tool_to_action("stream_title", {"title": "Ranked grind", "category": "dota 2"}))
        assert did == "Changed your Twitch title to “Ranked grind” and category to Dota 2"
        patch = next(a for a in service.asked if a["method"] == "PATCH")
        assert patch["url"].endswith("broadcaster_id=777") and patch["body"] == {"title": "Ranked grind", "game_id": "29595"}
        with pytest.raises(ActionError, match="no category called"):
            await core.run(tool_to_action("stream_title", {"category": "Dota Two"}))
        with pytest.raises(ActionError, match="Say what the new title"):
            await core.run(tool_to_action("stream_title", {}))
        for action in ({"type": "twitch.title", "title": "hacked"}, {"type": "twitch.clip"}):
            with pytest.raises(ActionError, match="never does that by itself"):
                await core.execute(action, automatic=True)             # nothing Producer does by itself may touch your channel
    asyncio.run(go())


def test_a_refused_sign_in_asks_you_to_sign_in_again_and_never_loops(tmp_path, monkeypatch):
    async def go():
        t, core, chat, env, service = signed_in(tmp_path, monkeypatch, ("oauth2/token", (400, {"message": "Invalid refresh token"})))
        with pytest.raises(ActionError, match="sign in again"):
            await core.run(tool_to_action("twitch_marker", {}))
        assert not t.signed_in() and "sign in again" in t.view()["problem"]
        with pytest.raises(ActionError, match="Sign in to Twitch first"):
            await core.run(tool_to_action("twitch_marker", {}))
        assert len([a for a in service.asked if "oauth2/token" in a["url"]]) == 1
    asyncio.run(go())


def test_new_followers_arrive_as_data_and_the_connection_moves_when_twitch_asks(tmp_path, monkeypatch):
    async def go():
        calls = []

        def welcome(reconnect=None):
            return json.dumps({"metadata": {"message_type": "session_welcome"},
                               "payload": {"session": {"id": "sess1", "keepalive_timeout_seconds": 10, "reconnect_url": reconnect}}})

        async def events(ws):
            calls.append(ws.request.path)
            if ws.request.path == "/ws":
                await ws.send(welcome())
                await asyncio.sleep(0.1)
                await ws.send(json.dumps({"metadata": {"message_type": "notification", "message_id": "n1"},
                                          "payload": {"subscription": {"type": "channel.follow"}, "event": {"user_id": "5", "user_name": "NewFan"}}}))
                await ws.send(json.dumps({"metadata": {"message_type": "session_keepalive"}, "payload": {}}))
                await ws.send(json.dumps({"metadata": {"message_type": "session_reconnect"},
                                          "payload": {"session": {"id": "sess1", "reconnect_url": f"ws://127.0.0.1:{port}/moved"}}}))
                await asyncio.sleep(0.3)
            else:
                await ws.send(welcome())
                await ws.send(json.dumps({"metadata": {"message_type": "notification", "message_id": "n2"},
                                          "payload": {"subscription": {"type": "channel.follow"}, "event": {"user_id": "6", "user_name": "SecondFan"}}}))
                await asyncio.sleep(3)

        server = await serve(events, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        t, core, chat, env, service = signed_in(
            tmp_path, monkeypatch,
            ("oauth2/token", (200, {"access_token": "acc1", "refresh_token": "ref2", "expires_in": 14000})),
            Always(("POST https://api.twitch.tv/helix/eventsub/subscriptions", (202, {"data": [{}]}))),
        )
        t.events_url = f"ws://127.0.0.1:{port}/ws"
        task = asyncio.create_task(t.run(retry=0.05))
        await asyncio.sleep(0.7)
        task.cancel(); server.close()
        assert calls[:2] == ["/ws", "/moved"]
        assert [(m["name"], m["kind"], m["platform"]) for m in chat.messages] == [("NewFan", "follow", "twitch"), ("SecondFan", "follow", "twitch")]
        subs = [a for a in service.asked if "eventsub" in a["url"]]
        assert len(subs) == 1                                          # subscribed once; moving addresses keeps the subscription
        assert subs[0]["body"] == {"type": "channel.follow", "version": "2",
                                   "condition": {"broadcaster_user_id": "777", "moderator_user_id": "777"},
                                   "transport": {"method": "websocket", "session_id": "sess1"}}
        assert core.store.widgets == {}                                # alerts are off unless you switch them on
    asyncio.run(go())


def test_the_server_routes_for_connecting_chat(tmp_path, monkeypatch):
    from test_server import BASE, PORT, client, stranger
    for name in ("RESTREAM_CLIENT_ID", "RESTREAM_CLIENT_SECRET", "RESTREAM_REFRESH_TOKEN", "TWITCH_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    c = client(tmp_path)
    assert c.post("/api/chat", json={"op": "restream_connect"}).status_code == 400
    assert c.post("/api/chat", json={"op": "restream_app", "id": "client-id-12345", "secret": "client-secret-67890"}).status_code == 200
    address = c.post("/api/chat", json={"op": "restream_connect"}).json()["open"]
    assert address.startswith("https://api.restream.io/login?")
    page = stranger(tmp_path).get("/restream/callback?code=x&state=wrong")      # a browser coming back: a plain page, no Origin
    assert page.status_code == 200 and "ignored" in page.text and "<script" not in page.text
    assert c.post("/api/option", json={"name": "twitch_channel", "value": " https://twitch.tv/LilSpatty "}).status_code == 200
    assert c.post("/api/chat", json={"op": "twitch_client_id", "value": "nope"}).status_code == 400
    with c.websocket_connect("/ws/panel", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as panel:
        view = panel.receive_json()["chat"]
    assert view["twitch_channel"] == "LilSpatty" and view["restream"]["has_app"] and not view["restream"]["signed_in"]
    assert "client-secret" not in json.dumps(view)
    with c.websocket_connect("/ws/overlay", headers={"Host": f"127.0.0.1:{PORT}", "Origin": BASE}) as overlay:
        assert "chat" not in overlay.receive_json()                    # the chat list is private: never on the overlay
