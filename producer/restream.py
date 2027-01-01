"""Kick chat (and Twitch chat, if it isn't already being read) through Restream's official chat connection.

Kick's own official route can only deliver to a public web address, which a home
PC isn't, and its unofficial route breaks without warning. Restream already sits
between you and both platforms, and offers one connection that carries both chats.
This reads it. It only listens; Producer never sends anything to chat.

It needs a "Restream app", which you create once on Restream's developer site, and
one sign-in in your browser. The app's ID and secret, and the sign-in that comes
back, are kept in .env with the other secrets.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import urllib.parse
from pathlib import Path
from typing import Any, Callable

from . import web
from .chat import Chat
from .settings import save_env_value

log = logging.getLogger("producer.restream")

LOGIN_URL = "https://api.restream.io/login"
TOKEN_URL = "https://api.restream.io/oauth/token"
CHAT_URL = "wss://chat.api.restream.io/ws"
TWITCH, KICK = 2, 29                      # Restream's numbers for where an event came from
TWITCH_TEXT, KICK_TEXT, KICK_SUB = 4, 25, 26
SILENCE = 75                              # Restream sends a heartbeat about every 45 seconds; this long without one means the line is dead


class Restream:
    def __init__(self, chat: Chat, env_path: Path | None, port: int,
                 call: Callable[..., Any] = web.call, chat_url: str = CHAT_URL) -> None:
        self.chat = chat
        self.env_path = env_path
        self.redirect = f"http://127.0.0.1:{port}/restream/callback"
        self.call = call
        self.chat_url = chat_url
        self._state: str | None = None
        self._ask_again = False
        self._wake = asyncio.Event()

    # ---- what is saved ---------------------------------------------------------

    def _get(self, name: str) -> str:
        return os.environ.get(name, "").strip()

    def _set(self, name: str, value: str) -> None:
        if self.env_path:
            save_env_value(self.env_path, name, value)
        else:
            os.environ[name] = value

    def has_app(self) -> bool:
        return bool(self._get("RESTREAM_CLIENT_ID") and self._get("RESTREAM_CLIENT_SECRET"))

    def signed_in(self) -> bool:
        return self.has_app() and bool(self._get("RESTREAM_REFRESH_TOKEN"))

    def save_app(self, client_id: Any, client_secret: Any) -> None:
        client_id, client_secret = str(client_id or "").strip(), str(client_secret or "").strip()
        if not (8 <= len(client_id) <= 200 and 8 <= len(client_secret) <= 300) or " " in client_id + client_secret:
            raise ValueError("That doesn't look like a Restream app's ID and secret.")
        self._set("RESTREAM_CLIENT_ID", client_id)
        self._set("RESTREAM_CLIENT_SECRET", client_secret)

    def forget(self) -> None:
        self._set("RESTREAM_REFRESH_TOKEN", "")
        self._wake.set()

    # ---- signing in ------------------------------------------------------------

    def sign_in_address(self) -> str:
        """The Restream page to open in your browser. It sends you back to Producer on this PC when you allow it."""
        if not self.has_app():
            raise ValueError("Save your Restream app's ID and secret first.")
        self._state = secrets.token_urlsafe(16)
        return LOGIN_URL + "?" + urllib.parse.urlencode(
            {"response_type": "code", "client_id": self._get("RESTREAM_CLIENT_ID"), "redirect_uri": self.redirect, "state": self._state})

    async def finish_sign_in(self, code: Any, state: Any) -> str:
        expected, self._state = self._state, None
        if not expected or not isinstance(state, str) or not secrets.compare_digest(state, expected):
            return "That sign-in didn't start from Producer, so it was ignored. Click Connect Restream again."
        if not isinstance(code, str) or not code:
            return "Restream didn't allow the connection. Click Connect Restream to try again."
        status, answer = await self.call("POST", TOKEN_URL, basic=(self._get("RESTREAM_CLIENT_ID"), self._get("RESTREAM_CLIENT_SECRET")),
                                         form={"grant_type": "authorization_code", "redirect_uri": self.redirect, "code": code})
        if status != 200 or not answer.get("refresh_token"):
            return "Restream refused the sign-in. Check the app's ID, secret and redirect address, then try again."
        self._set("RESTREAM_REFRESH_TOKEN", str(answer["refresh_token"]))
        self._access = str(answer.get("access_token") or "")
        self._wake.set()
        return "Restream is connected. You can close this tab."

    async def _access_token(self) -> str | None:
        ready, self._access = getattr(self, "_access", ""), ""
        if ready:
            return ready          # fresh from signing in a moment ago
        try:
            status, answer = await self.call("POST", TOKEN_URL, basic=(self._get("RESTREAM_CLIENT_ID"), self._get("RESTREAM_CLIENT_SECRET")),
                                             form={"grant_type": "refresh_token", "refresh_token": self._get("RESTREAM_REFRESH_TOKEN")})
        except web.WebError:
            self.chat.status("kick", "waiting", "Can't reach Restream right now. Trying again by itself.")
            return None
        if status == 200 and answer.get("access_token") and answer.get("refresh_token"):
            # Restream gives a new sign-in each time and cancels the old one, so the new one is saved at once.
            self._set("RESTREAM_REFRESH_TOKEN", str(answer["refresh_token"]))
            return str(answer["access_token"])
        if status in (400, 401):
            self._set("RESTREAM_REFRESH_TOKEN", "")
            self._ask_again = True
            self.chat.status("kick", "off", "Restream needs you to sign in again: click Connect Restream.")
        else:
            self.chat.status("kick", "waiting", "Restream isn't answering properly right now. Trying again by itself.")
        return None

    # ---- reading ---------------------------------------------------------------

    def handle(self, message: dict[str, Any]) -> None:
        """One message from Restream's chat connection. Data only."""
        action, payload = message.get("action"), message.get("payload")
        if not isinstance(payload, dict):
            return
        if action == "connection_info" and payload.get("eventSourceId") == KICK:
            if payload.get("status") == "connected":
                self.chat.status("kick", "on", "Reading Kick chat through Restream")
            elif payload.get("status") == "error":
                why = str(payload.get("reason") or "")
                note = ("Kick chat starts once you are live through Restream." if why == "event_not_started"
                        else "Restream has lost its link to Kick: reconnect Kick on restream.io." if "expired" in why
                        else "Restream can't read Kick chat right now.")
                self.chat.status("kick", "waiting", note)
            return
        if action != "event":
            return
        source, kind, event = payload.get("eventSourceId"), payload.get("eventTypeId"), payload.get("eventPayload")
        if not isinstance(event, dict) or event.get("bot"):
            return
        author = event.get("author") if isinstance(event.get("author"), dict) else {}
        found = None
        if source == KICK and kind == KICK_TEXT:
            found = self.chat.receive("kick", author.get("username"), event.get("text"), user_id=author.get("id"))
        elif source == KICK and kind == KICK_SUB:
            gifted = event.get("giftedTo") if isinstance(event.get("giftedTo"), list) else []
            months = event.get("subscribedFor")
            found = self.chat.receive("kick", author.get("username"), kind="gift" if gifted else "sub",
                                      detail=f"{len(gifted)} gifted" if gifted else f"{months} months" if isinstance(months, int) and months > 1 else "")
        elif source == TWITCH and kind == TWITCH_TEXT and self.chat.sources.get("twitch", {}).get("state") != "on":
            # Twitch is normally read directly, which gives more. This is only the fallback when that is down.
            found = self.chat.receive("twitch", author.get("displayName") or author.get("username"), event.get("text"),
                                      user_id=author.get("id"), message_id=event.get("twitchMessageId"), first=bool(event.get("firstMessage")))
        if found:
            self.chat._changed()

    async def run(self, retry: float = 10.0) -> None:
        """Stay connected for as long as Producer runs."""
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        wait = retry
        while True:
            self._wake.clear()
            if not self.signed_in():
                if not self._ask_again:
                    self.chat.status("kick", "off", "Connect Restream to read Kick chat." if self.has_app()
                                     else "To read Kick chat, make a Restream app and connect it (see the guide).")
                await self._wake.wait()
                continue
            self._ask_again = False
            token = await self._access_token()
            if token:
                try:
                    async with connect(f"{self.chat_url}?accessToken={urllib.parse.quote(token)}", open_timeout=10, max_size=256 * 1024, proxy=None) as ws:
                        self.chat.status("kick", "waiting", "Connected to Restream. Waiting for Kick chat.")
                        wait = retry
                        while self.signed_in():
                            message = json.loads(await asyncio.wait_for(ws.recv(), SILENCE))
                            if isinstance(message, dict):
                                self.handle(message)
                except asyncio.CancelledError:
                    raise
                except (OSError, ConnectionClosed, asyncio.TimeoutError, ValueError):
                    self.chat.status("kick", "waiting", "Lost the connection to Restream. Trying again by itself.")
                except Exception:
                    log.warning("Reading chat through Restream failed", exc_info=True)
                    self.chat.status("kick", "waiting", "Reading chat through Restream hit a problem. Trying again by itself.")
            try:
                await asyncio.wait_for(self._wake.wait(), wait)
            except asyncio.TimeoutError:
                pass
            wait = min(wait * 2, 300)

    def view(self) -> dict[str, Any]:
        return {"has_app": self.has_app(), "signed_in": self.signed_in(), "redirect": self.redirect}
