"""The parts of Twitch that need you to sign in: new followers, stream markers, clips, and the title.

Reading chat needs none of this (see chat.py). This is for the rest. You make a
"Twitch app" once on Twitch's developer site, of the kind called Public, and give
Producer its Client ID. There is no secret to store. Then you sign in by typing a
short code at twitch.tv/activate, the way you would on a TV.

What it asks Twitch for, and nothing more:

- to see who follows your channel (for follower alerts)
- to change your stream's title and game, and add stream markers
- to make clips

What it does with that:

- a new follower becomes a "follow" in chat's data (an alert if you've switched those on)
- "mark that" adds a stream marker; "clip that" adds one too while you're live
- "make a Twitch clip", "change the title to ...", "set the game to ..." when YOU ask

The sign-in Twitch gives back is kept in .env with the other secrets.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from . import web
from .chat import Chat
from .config import Config
from .settings import save_env_value
from .state import ActionError

log = logging.getLogger("producer.twitch")

DEVICE_URL = "https://id.twitch.tv/oauth2/device"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"
API = "https://api.twitch.tv/helix"
EVENTS_URL = "wss://eventsub.wss.twitch.tv/ws"
SCOPES = "moderator:read:followers channel:manage:broadcast clips:edit"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class Twitch:
    def __init__(self, chat: Chat, config: Config, env_path: Path | None,
                 call: Callable[..., Any] = web.call, events_url: str = EVENTS_URL,
                 now: Callable[[], float] = time.time) -> None:
        self.chat = chat
        self.config = config
        self.env_path = env_path
        self.call = call
        self.events_url = events_url
        self.now = now
        self.code: dict[str, Any] | None = None      # the short code to type at twitch.tv/activate, while signing in
        self.problem = ""
        self.user: dict[str, str] | None = None      # id and name, once signed in
        self._access = ""
        self._access_until = 0.0
        self._wake = asyncio.Event()
        self.min_wait: float = 2          # seconds between checks while you type the code
        self._signing_in: asyncio.Task | None = None
        self._refreshing = asyncio.Lock()

    # ---- what is saved -----------------------------------------------------------

    def client_id(self) -> str:
        return str(self.config["twitch_client_id"] or "")

    def _refresh_token(self) -> str:
        return os.environ.get("TWITCH_REFRESH_TOKEN", "").strip()

    def _save_refresh(self, value: str) -> None:
        if self.env_path:
            save_env_value(self.env_path, "TWITCH_REFRESH_TOKEN", value)
        else:
            os.environ["TWITCH_REFRESH_TOKEN"] = value

    def signed_in(self) -> bool:
        return bool(self.client_id() and self._refresh_token())

    def save_client_id(self, value: Any) -> None:
        value = str(value or "").strip()
        if not re.fullmatch(r"[a-z0-9]{20,40}", value):
            raise ValueError("That doesn't look like a Twitch Client ID (about 30 letters and numbers).")
        self.config.set("twitch_client_id", value)

    def sign_out(self) -> None:
        self._save_refresh("")
        self._access, self.user, self.code = "", None, None
        self._wake.set()

    # ---- signing in with a short code ----------------------------------------------

    async def start_sign_in(self) -> dict[str, Any]:
        if not self.client_id():
            raise ValueError("Save your Twitch app's Client ID first.")
        status, answer = await self.call("POST", DEVICE_URL, form={"client_id": self.client_id(), "scopes": SCOPES})
        if status != 200 or not answer.get("device_code"):
            raise ValueError("Twitch didn't accept that Client ID. Check it, and that the app's type is Public.")
        self.code = {"code": str(answer.get("user_code") or ""), "address": str(answer.get("verification_uri") or "https://www.twitch.tv/activate"),
                     "until": self.now() + int(answer.get("expires_in") or 1800)}
        self.problem = ""
        if self._signing_in:
            self._signing_in.cancel()
        self._signing_in = asyncio.create_task(self._wait_for_code(str(answer["device_code"]), max(self.min_wait, float(answer.get("interval", 5) or 0))))
        return self.code

    async def _wait_for_code(self, device_code: str, every: int) -> None:
        while self.code and self.now() < self.code["until"]:
            await asyncio.sleep(every)
            try:
                status, answer = await self.call("POST", TOKEN_URL, form={
                    "client_id": self.client_id(), "scopes": SCOPES, "device_code": device_code, "grant_type": DEVICE_GRANT})
            except web.WebError:
                continue
            if status == 200 and answer.get("refresh_token"):
                self._save_refresh(str(answer["refresh_token"]))
                self._access = str(answer.get("access_token") or "")
                self._access_until = self.now() + int(answer.get("expires_in") or 3600) - 120
                self.code = None
                self._wake.set()
                await self.chat.core.notify()
                return
            if str(answer.get("message") or "") != "authorization_pending":
                break             # refused, or the code is no longer good
        self.code = None
        self.problem = "The Twitch sign-in wasn't finished. Click Sign in to Twitch to get a new code."
        await self.chat.core.notify()

    async def _token(self) -> str:
        """A working sign-in for one request. Twitch's are short-lived, so a fresh one is fetched when needed."""
        async with self._refreshing:
            if self._access and self.now() < self._access_until:
                return self._access
            if not self.signed_in():
                raise ActionError("Sign in to Twitch first, in the Chat section of the control panel.")
            try:
                status, answer = await self.call("POST", TOKEN_URL, form={
                    "grant_type": "refresh_token", "refresh_token": self._refresh_token(), "client_id": self.client_id()})
            except web.WebError as err:
                raise ActionError(str(err)) from None
            if status == 200 and answer.get("access_token") and answer.get("refresh_token"):
                # Each of these can be used once, so the new one is saved before anything else happens.
                self._save_refresh(str(answer["refresh_token"]))
                self._access = str(answer["access_token"])
                self._access_until = self.now() + int(answer.get("expires_in") or 3600) - 120
                return self._access
            if status in (400, 401):
                self._save_refresh("")
                self.user = None
                self.problem = "Twitch needs you to sign in again (it asks about once a month)."
                raise ActionError(self.problem)
            raise ActionError("Twitch isn't answering properly right now.")

    async def _api(self, method: str, path: str, body: dict[str, Any] | None = None, again: bool = True) -> tuple[int, Any]:
        token = await self._token()
        try:
            status, answer = await self.call(method, API + path, body=body, headers={"Authorization": f"Bearer {token}", "Client-Id": self.client_id()})
        except web.WebError as err:
            raise ActionError(str(err)) from None
        if status == 401 and again:
            self._access = ""
            return await self._api(method, path, body, again=False)
        return status, answer if isinstance(answer, dict) else {}

    async def _me(self) -> dict[str, str]:
        if self.user is None:
            status, answer = await self._api("GET", "/users")
            rows = answer.get("data") or []
            if status != 200 or not rows:
                raise ActionError("Twitch wouldn't say which account is signed in.")
            self.user = {"id": str(rows[0]["id"]), "name": str(rows[0].get("display_name") or rows[0].get("login") or "")}
        return self.user

    # ---- things you can ask for -------------------------------------------------------

    async def marker(self, note: str = "") -> str:
        me = await self._me()
        note = " ".join(str(note or "").split())[:140]
        status, answer = await self._api("POST", "/streams/markers", {"user_id": me["id"], **({"description": note} if note else {})})
        if status == 200:
            at = ((answer.get("data") or [{}])[0]).get("position_seconds")
            where = f" at {int(at) // 3600}:{int(at) % 3600 // 60:02d}:{int(at) % 60:02d}" if isinstance(at, (int, float)) else ""
            return f"Added a Twitch stream marker{where}" + (f" ({note})" if note else "")
        if status == 404:
            raise ActionError("Twitch wouldn't add a marker. You need to be live on Twitch, with “Store past broadcasts” switched on in your Twitch settings.")
        raise ActionError("Twitch wouldn't add a marker just now.")

    async def clip(self) -> str:
        me = await self._me()
        status, answer = await self._api("POST", f"/clips?broadcaster_id={me['id']}")
        row = (answer.get("data") or [{}])[0]
        if status == 202 and row.get("id"):
            return f"Asked Twitch for a clip. It appears on your channel in about a minute (clips.twitch.tv/{row['id']})"
        if status == 404:
            raise ActionError("Twitch can only clip while you are live there.")
        raise ActionError("Twitch wouldn't make a clip just now (clips may be switched off for the channel).")

    async def set_title(self, title: Any = None, game: Any = None) -> str:
        me = await self._me()
        changes: dict[str, Any] = {}
        done = []
        title = " ".join(str(title or "").split())[:140]
        if title:
            changes["title"] = title
            done.append(f"title to “{title}”")
        game = " ".join(str(game or "").split())[:80]
        if game:
            status, answer = await self._api("GET", "/games?name=" + urllib.parse.quote(game))
            rows = answer.get("data") or []
            if status != 200 or not rows:
                raise ActionError(f"Twitch has no category called exactly “{game}”. Say it the way Twitch spells it.")
            changes["game_id"] = str(rows[0]["id"])
            done.append(f"category to {rows[0].get('name', game)}")
        if not changes:
            raise ActionError("Say what the new title or category should be.")
        status, _ = await self._api("PATCH", f"/channels?broadcaster_id={me['id']}", changes)
        if status != 204:
            raise ActionError("Twitch wouldn't accept that change.")
        return "Changed your Twitch " + " and ".join(done)

    # ---- new followers ---------------------------------------------------------------------

    async def run(self, retry: float = 10.0) -> None:
        """Listen for new followers for as long as Producer runs. Twitch pushes them over one connection."""
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        wait, address, moved = retry, self.events_url, False
        while True:
            self._wake.clear()
            if not self.signed_in():
                await self._wake.wait()
                continue
            try:
                me = await self._me()
                async with connect(address, open_timeout=10, max_size=256 * 1024, proxy=None) as ws:
                    address, quiet = self.events_url, 40.0
                    while self.signed_in():
                        message = json.loads(await asyncio.wait_for(ws.recv(), quiet + 10))
                        kind = (message.get("metadata") or {}).get("message_type")
                        payload = message.get("payload") or {}
                        session = payload.get("session") or {}
                        if kind == "session_welcome":
                            quiet = float(session.get("keepalive_timeout_seconds") or 30)
                            if not moved:     # after a move Twitch carries the subscription over
                                status, _ = await self._api("POST", "/eventsub/subscriptions", {
                                    "type": "channel.follow", "version": "2",
                                    "condition": {"broadcaster_user_id": me["id"], "moderator_user_id": me["id"]},
                                    "transport": {"method": "websocket", "session_id": session.get("id")}})
                                if status not in (202, 409):
                                    raise ValueError("Twitch refused the follower subscription")
                            self.problem, wait, moved = "", retry, False
                            await self.chat.core.notify()
                        elif kind == "session_reconnect" and session.get("reconnect_url"):
                            address, moved = str(session["reconnect_url"]), True      # Twitch asks to move to another address
                            break
                        elif kind == "notification" and (payload.get("subscription") or {}).get("type") == "channel.follow":
                            event = payload.get("event") or {}
                            if self.chat.receive("twitch", event.get("user_name") or event.get("user_login"), kind="follow",
                                                 user_id=event.get("user_id"), message_id=(message.get("metadata") or {}).get("message_id")):
                                self.chat._changed()
                        elif kind == "revocation":
                            raise ValueError("Twitch withdrew the follower subscription")
                    if moved and address != self.events_url:
                        continue
                    moved = False
            except asyncio.CancelledError:
                raise
            except ActionError:
                pass              # the sign-in needs redoing; the panel already says so
            except (OSError, ConnectionClosed, asyncio.TimeoutError, ValueError, KeyError):
                address, moved = self.events_url, False
            except Exception:
                log.warning("Listening for Twitch followers failed", exc_info=True)
                address, moved = self.events_url, False
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
            wait = min(wait * 2, 300)

    def view(self) -> dict[str, Any]:
        code = self.code if self.code and self.now() < self.code["until"] else None
        return {
            "has_client_id": bool(self.client_id()), "signed_in": self.signed_in(),
            "name": (self.user or {}).get("name"), "problem": self.problem,
            "code": {"code": code["code"], "address": code["address"]} if code else None,
        }
