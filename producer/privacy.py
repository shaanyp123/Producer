"""What may be shown to Claude, decided on this PC before any picture leaves it.

Every picture of the stream that goes to Claude passes through here first.
Two checks, neither of which needs anything installed or costs anything:

1. The scene. A scene that shows a window or a whole screen can show anything
   that is on that window or screen: an account page, a balance, a key. So a
   picture of such a scene is not sent unless you have said that scene is fine.
   You can also block any other scene.

2. The control panel. The panel carries a strip of coloured blocks that Producer
   can recognise exactly. If the strip is in the picture, the panel is on stream:
   the picture is not sent, and you get a warning.

Producer still works without the picture: it knows where its own widgets are by
measurement. It just can't see what is behind them in those moments.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from .config import Config
from .core import Core
from .picture import Thumbnail, read_png, shows_panel_marker

CHECK_WIDTH = 320          # the small copy that is checked; big enough to find the panel's strip
PANEL_WARNING = 20         # seconds the "panel is on stream" warning stays up after it was last seen
RULES = ("auto", "allow", "block")


class Privacy:
    def __init__(self, core: Core, config: Config) -> None:
        self.core = core
        self.config = config
        self.panel_seen_at = 0.0       # when the control panel was last found in a picture of the stream
        self.held_back = 0             # pictures not sent, since Producer started
        self._warned = False

    # ---- the rule for a scene ------------------------------------------------

    def rule(self, scene: str | None) -> str:
        rule = (self.config["private_scenes"] or {}).get(scene or "")
        return rule if rule in RULES else "auto"

    def set_rule(self, scene: str, rule: str) -> None:
        rules = {k: v for k, v in (self.config["private_scenes"] or {}).items() if k != scene}
        if rule in ("allow", "block"):
            rules[scene] = rule
        self.config.set("private_scenes", rules)

    def scene_reason(self) -> str | None:
        """Why pictures of the scene that is live right now are not sent, or None if they may be."""
        obs = self.core.obs
        scene = obs.current_scene
        rule = self.rule(scene)
        if rule == "allow":
            return None
        if rule == "block":
            return f"You've told me not to send pictures of “{scene}”."
        shows = obs.screen_sources
        if shows is None:
            return "I couldn't tell what this scene shows, so I'm sending no pictures of it."
        if shows:
            return f"“{scene}” shows a window or screen ({', '.join(shows[:3])}), which could have anything on it."
        return None

    # ---- the checks ----------------------------------------------------------

    async def glance(self) -> Thumbnail | None:
        """A small copy of the stream's picture. It stays on this PC."""
        tiny = await self.core.obs.thumbnail(CHECK_WIDTH)
        return await asyncio.to_thread(read_png, tiny) if tiny else None

    async def may_send(self, small: Thumbnail | None) -> bool:
        """May a picture of the stream as it is right now be shown to Claude?"""
        if self.scene_reason():
            self.held_back += 1
            return False
        if small is None:
            # No small copy could be had (an OBS that can't make one). The scene rule above still holds.
            return True
        if await asyncio.to_thread(shows_panel_marker, small):
            self.held_back += 1
            self.panel_seen_at = time.time()
            if not self._warned:
                self._warned = True
                self.core.store.add_log("The control panel is showing on stream. I'm sending no pictures to Claude while it is.", source="watching")
                await self.core.notify()
            return False
        if self._warned and time.time() - self.panel_seen_at > PANEL_WARNING:
            self._warned = False
            await self.core.notify()
        return True

    async def picture(self, width: int) -> str | None:
        """A picture of the stream for Claude, or None if one may not be sent right now."""
        if not await self.may_send(await self.glance()):
            return None
        return await self.core.obs.screenshot(width)

    # ---- what the control panel shows ----------------------------------------

    def view(self) -> dict[str, Any]:
        obs = self.core.obs
        return {
            "scene": obs.current_scene,
            "rule": self.rule(obs.current_scene),
            "reason": self.scene_reason() if obs.connected else None,
            "panel_on_stream": time.time() - self.panel_seen_at < PANEL_WARNING,
            "held_back": self.held_back,
            "scenes": {scene: self.rule(scene) for scene in obs.scenes},
        }
