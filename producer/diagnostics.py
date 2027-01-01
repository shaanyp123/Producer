"""A report you can copy and paste when something isn't working.

It is built from a fixed list of things that are safe and useful to share:
versions, what is switched on, what is connected, problems Producer has
noticed, the last lines of the log and the last lines of the Activity list.
Nothing else is included, and the whole report passes through the same scrub
as the log, so a key or password can't end up in it. The people in your
Discord call are counted, not named, and the notes you typed are left out. Nothing is sent anywhere: the
report is shown to you and you decide whether to paste it.
"""

from __future__ import annotations

import platform
import sys
import time
from typing import Any

from .logs import scrub


def _pick(source: Any, *names: str) -> dict[str, Any]:
    return {name: source.get(name) for name in names} if isinstance(source, dict) else {}


def report(view: dict[str, Any], log_lines: list[str], update: dict[str, Any] | None = None) -> str:
    obs, voice, brain = view.get("obs") or {}, view.get("voice") or {}, view.get("brain") or {}
    vision, privacy, discord = view.get("vision") or {}, view.get("privacy") or {}, view.get("discord") or {}
    costs = view.get("costs") or {}
    widgets = view.get("widgets") or []
    kinds: dict[str, int] = {}
    for widget in widgets:
        kinds[widget.get("kind", "?")] = kinds.get(widget.get("kind", "?"), 0) + 1
    facts = {
        "Producer": {**_pick(update or {}, "version", "channel", "status"), "build": view.get("build")},
        "This PC": {"system": f"{platform.system()} {platform.release()} ({platform.version()})",
                    "python": sys.version.split()[0]},
        "OBS": {**_pick(obs, "connected", "error", "needs_password", "recording", "streaming"),
                "scenes": len(obs.get("scenes") or []), "sources_in_scene": len(obs.get("sources") or []),
                "audio_inputs": len(obs.get("audio") or [])},
        "Requests": _pick(brain, "ready", "has_key", "problem", "busy", "waiting", "requests"),
        "Voice": {**_pick(voice, "state", "ready", "problems", "talk_key", "talk_mode", "last_hold", "speech_model",
                          "always_listen", "background_on"),
                  "microphone_found": bool(voice.get("microphone")), "counter_keys": len(voice.get("counter_keys") or [])},
        "Seeing the stream": _pick(vision, "mode", "seconds", "looks", "skipped", "problem"),
        "Privacy": _pick(privacy, "rule", "reason", "panel_on_stream", "held_back"),
        "Discord": {**_pick(discord, "on", "state", "message", "noise", "token_saved", "health"),
                    "people_in_call": len(discord.get("people") or []), "bots_in_call": len(discord.get("bots") or [])},
        "Dota": _pick(view.get("dota") or {}, "set_up", "receiving", "phase"),
        "Warnings showing": [a.get("id") for a in (view.get("helpers") or {}).get("alerts") or []],
        "Widgets": {"count": len(widgets), "by_kind": kinds, "saved_designs": len(view.get("saved") or [])},
        "Memory": {**_pick(view.get("memory") or {}, "paused", "new", "suggested"),
                   "items": len((view.get("memory") or {}).get("items") or [])},
        "Spending": _pick(costs, "month_total", "session_total", "limit", "over_limit"),
        "Options": _pick(view.get("options") or {}, "approve_new_widgets", "brain_model"),
    }
    lines = [f"PRODUCER DIAGNOSTICS  {time.strftime('%Y-%m-%d %H:%M')}", ""]
    for heading, values in facts.items():
        if not isinstance(values, dict):
            if values:
                lines.append(f"{heading}: {values}")
            continue
        lines.append(f"{heading}:")
        lines += [f"  {name}: {value}" for name, value in values.items() if value not in (None, "", [], {})]
    test = view.get("selftest") or {}
    if test.get("rows"):
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(test["when"])) if test.get("when") else "running"
        lines += ["", f"Self-test ({when}{', with Claude' if test.get('with_claude') else ', this PC only'}):"]
        marks = {"yes": "OK  ", "no": "FAIL", "unknown": "??  "}
        lines += [f"  {marks.get(r.get('state'), '??  ')} {r.get('what')}" + (f"  ({r['note']})" if r.get("note") else "") for r in test["rows"]]
    else:
        lines += ["", "Self-test: not run yet. Click Run the self-test, then copy this again."]
    lines += ["", "Last activity (newest first):"]
    for entry in (view.get("log") or [])[:30]:
        when = time.strftime("%H:%M:%S", time.localtime(entry.get("time", 0)))
        heard = f"  heard: “{entry['heard']}”" if entry.get("heard") else ""
        lines.append(f"  {when} [{entry.get('source')}] {entry.get('did')}{heard}")
    if log_lines:
        lines += ["", "Last lines of the log:"] + [f"  {line}" for line in log_lines[-150:]]
    else:
        lines += ["", "The log is empty."]
    return scrub("\n".join(lines))
