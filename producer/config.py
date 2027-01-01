"""Small saved preferences: the push-to-talk key, counter keys, microphone and options."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "talk_key": None,        # e.g. "f9" or "mouse:x2"; chosen in the control panel
    "talk_mode": "hold",     # hold = talk while the key is held; tap = press once to start, again to finish
    "counter_keys": {},      # key name -> {"id": widget id, "item": part number, "delta": +1 or -1}
    "always_listen": True,   # background listening for trackers (only runs while a tracker exists)
    "microphone": None,      # device name; None means "find the Yeti, else Windows default"
    "discord_on": False,     # the Discord call helper (who's talking, talk time, soundboard counter)
    "discord_noise": "low",  # how much quiet noise to ignore: off | low | medium | high
    "discord_transcribe": False,  # turn speech in the call into text, on this PC, for trackers
    "discord_me": None,           # which person in the call is you (your own voice is heard through your microphone instead)
    "discord_left_out": [],       # people whose speech is never turned into text
    "discord_names": {},     # Discord user id -> the name to show on stream instead
    "speech_model": "base.en",  # speech-to-text for the talk key: base.en (fast) | small.en | medium.en (most accurate, slowest)
    "brain_model": "fast",      # which Claude model handles requests: fast (Haiku) | smart (Sonnet, about 20x the price)
    "notes": "",                # the streamer's own standing notes for Producer, typed in the control panel
    "vision": "always",      # seeing the stream: off | ask (with each request) | always (keeps watching)
    "vision_seconds": 8,     # how often it looks when watching all the time
    "quick_commands": True,  # simple requests ("switch to gaming", "add a death") are handled on this PC, without Claude
    "shortcuts": {},         # sentences of yours Claude has handled identically twice; they now run on this PC
    "paused": False,         # the panic button: Producer does nothing by itself while this is on
    "routines": [],          # "when this happens, do that", each one made by you
    "reminders": [],         # things you asked to be reminded of: when each is due, and the words
    "warnings": {},          # private warnings: kind -> on or off (unset = on). Kinds: muted, health, picture
    "warnings_quiet": {},    # kind -> scenes where that warning stays quiet
    "twitch_channel": "",    # your Twitch channel name, to read its chat (no sign-in needed)
    "twitch_client_id": "",  # your Twitch app's Client ID (not a secret), for followers, markers, clips and the title
    "chat_alerts": False,    # short silent alerts on stream for followers, subs and raids
    "chat_alert_kinds": {},  # kind -> on or off (unset = on): follow, sub, resub, gift, raid
    "dota_token": None,      # a made-up password in the file Producer writes for Dota, so only Dota can send game data
    "dota_cfg": None,        # where that file is, so it can be removed again
    "dota_matches": [],      # ids of matches already counted in the record, so a restart can't count one twice
    "private_scenes": {},    # scene name -> "allow" or "block": whether pictures of it may be shown to Claude (unset = decide by what it shows)
    "approve_new_widgets": False,  # newly designed widgets wait for a click in the panel before going live
}


class Config:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.data = json.loads(json.dumps(DEFAULTS))
        if path and path.exists():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(saved, dict):
                    self.data.update({k: v for k, v in saved.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
