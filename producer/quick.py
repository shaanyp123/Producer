"""Common requests understood on this PC: instant, free, and working with the internet down.

"Switch to gaming", "add a death", "clip that", "mute my mic", "undo". For
sentences like these there is nothing to think about, so there is no reason to
wait a second for Claude or pay for the answer.

The rule that keeps this safe is strictness. The WHOLE sentence has to fit one of
the patterns below, and any name in it has to match exactly one real scene, source,
counter or widget. "Switch to gaming" fits. "Switch to gaming when the match
starts" does not, so it goes to Claude as before. When in any doubt, this returns
nothing and Claude handles the request: a missed shortcut costs a second, a wrong
guess would do the wrong thing on stream.

Two things are never handled here: starting or stopping the stream, and anything
that designs or removes a widget.

Names are matched the way they are heard, not the way they are spelled: case,
punctuation and a trailing "s" are ignored, and a near-miss from the speech
engine ("gamin" for "Gaming") is accepted only when it is close to one name and
clearly not close to any other.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .core import Core

POLITE = re.compile(r"^(?:hey |ok |okay )?(?:producer )?(?:please |can you |could you |would you |go ahead and )*|(?: please| for me| now| thanks| thank you)+$")
NUMBERS = {"a": 1, "an": 1, "one": 1, "another": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
           "eight": 8, "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty five": 45, "sixty": 60, "ninety": 90}
NUMBER = r"(\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + ")"
CLOSE_ENOUGH = 0.84     # how alike a misheard name must be
CLEAR_WINNER = 0.15     # and how much closer than the next best name


def tidy(text: str) -> str:
    text = re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("’", "'"))
    text = re.sub(r"\s+", " ", text).strip()
    before = None
    while before != text:                 # "producer, can you please ..." and "... please"
        before, text = text, POLITE.sub("", text).strip()
    return text


def number(word: str | None, default: int = 1) -> int:
    if not word:
        return default
    return int(word) if word.isdigit() else NUMBERS[word]


def _plain(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", name.lower())).strip()


def single(word: str) -> str:
    """"deaths" and "death", "losses" and "loss" are the same word."""
    if word.endswith("sses"):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def pick(said: str, names: list[str]) -> str | None:
    """The one name that was meant, or None if it isn't certain."""
    said = _plain(said)
    if not said or not names:
        return None
    plain = {name: _plain(name) for name in names}
    for test in (lambda p: p == said, lambda p: single(p) == single(said)):
        exact = [name for name, p in plain.items() if test(p)]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            return None
    if len(said) < 4:
        return None                       # too short to correct safely
    scored = sorted(((SequenceMatcher(None, said, p).ratio(), name) for name, p in plain.items()), reverse=True)
    best, runner_up = scored[0], scored[1] if len(scored) > 1 else (0.0, "")
    if best[0] >= CLOSE_ENOUGH and best[0] - runner_up[0] >= CLEAR_WINNER:
        return best[1]
    return None


def _counter_part(said: str, core: Core) -> tuple[str, int] | None:
    """Which counter, and which part of it, a word like "deaths" or "wins" means. Must be the only candidate."""
    stem = single(_plain(said))
    if not stem:
        return None
    found: list[tuple[str, int]] = []
    for widget in core.store.widgets.values():
        if widget["kind"] != "counter" or widget.get("feed"):
            continue                      # fed counters (Dota record, soundboard) keep their own count
        if single(_plain(widget["title"])) == stem:
            found.append((widget["id"], 0))
            continue
        for index, item in enumerate(widget["items"]):
            label = _plain(item["label"])
            # A one-letter part such as "W" also answers to "win" or "wins".
            if label and (single(label) == stem or (len(label) == 1 and stem[0] == label and stem in ("win", "loss", "kill", "death", "assist", "draw", "tie"))):
                found.append((widget["id"], index))
    return found[0] if len(found) == 1 else None


def quick_action(text: str, core: Core) -> dict[str, Any] | None:
    """The action a simple, unmistakable request asks for, or None to leave it to Claude."""
    said = tidy(text)
    if not said or len(said) > 90:
        return None
    obs = core.obs

    def whole(pattern: str) -> re.Match[str] | None:
        return re.fullmatch(pattern, said)

    if whole(r"panic|pause everything|stop everything|stop doing (?:things|stuff|anything) (?:by yourself|on your own)|hands off"):
        return {"type": "pause.set", "on": True}
    if whole(r"resume(?: everything)?|unpause(?: everything)?|carry on|you can carry on|hands back on"):
        return {"type": "pause.set", "on": False}
    if whole(r"undo(?: that| it| the last (?:one|thing))?|take that back"):
        return {"type": "undo"}

    if m := whole(r"(?:switch|go|cut|change|swap|flip)(?: over| back)? to (?:the |my )?(.+?)(?: scene| screen)?"):
        scene = pick(m[1], obs.scenes)
        return {"type": "obs.scene", "scene": scene} if scene else None

    if whole(r"clip (?:that|it|this)|save (?:that|the last) clip"):
        return {"type": "obs.clip", "note": None}
    if whole(r"(?:mark|bookmark) (?:that|this|it)|(?:add|put|drop) a (?:stream )?marker(?: here)?"):
        return {"type": "twitch.marker", "note": None} if core.twitch is not None and core.twitch.signed_in() else None
    if whole(r"(?:instant )?replay(?: that| it)?|(?:show|play|run) (?:that|it) (?:again|back)|(?:show|play|run|roll) (?:the |an |a )?(?:instant )?replay"):
        return {"type": "obs.replay", "seconds": None, "slow": None}
    if whole(r"(?:stop|end|hide|cancel|kill) (?:the )?(?:instant )?replay"):
        return {"type": "obs.replay_stop"}

    if m := whole(r"(start|stop|begin|end|pause) (?:the )?recording|(start|stop) record"):
        word = m[1] or m[2]
        return {"type": "obs.record", "active": word in ("start", "begin")} if word != "pause" else None

    if m := whole(r"(mute|unmute|un mute) (?:the |my )?(.+)"):
        muted = m[1] == "mute"
        wanted = m[2]
        names = [a["name"] for a in obs.audio]
        if wanted in ("mic", "microphone", "mike", "self", "me", "myself"):
            mics = [name for name in names if name in obs.microphones]
            return {"type": "obs.mute", "input": mics[0], "muted": muted} if len(mics) == 1 else None
        name = pick(wanted, names)
        return {"type": "obs.mute", "input": name, "muted": muted} if name else None

    # Counters: "add a death", "plus two wins", "another loss", "one more kill", "minus one death", "deaths plus one".
    # Making or deleting a counter ("add a deaths counter", "remove the deaths counter") is never handled here.
    sign, amount, what = 0, None, None
    if m := whole(r"(?:add|plus|bump)(?: " + NUMBER + r")?(?: more)? (.+)"):
        sign, amount, what = 1, m[1], m[2]
    elif m := whole(r"(?:another|one more) (.+)"):
        sign, amount, what = 1, None, m[1]
    elif m := whole(r"(?:minus|subtract|take away|take off)(?: " + NUMBER + r")? (.+)") or whole(r"remove " + NUMBER + r" (.+)"):
        sign, amount, what = -1, m[1], m[2]
    elif m := whole(r"(.+?) (plus|minus) " + NUMBER):
        sign, amount, what = (1 if m[2] == "plus" else -1), m[3], m[1]
    if sign and what:
        if m := re.fullmatch(r"(?:to|from|on) (?:the |my )?(.+?)(?: counter)?", what):
            what = m[1]                   # "add one to the deaths counter"
        elif what.endswith(" counter") or what.startswith("the "):
            return None                   # "add a deaths counter", "take off the timer": not a count
        part = _counter_part(what, core)
        if part:
            return {"type": "counter.add", "id": part[0], "item": part[1], "delta": sign * number(amount)}
        return None

    if m := whole(r"(hide|show|bring back|bring up|put up|take down|put away) (?:the |my )(.+?)(?: widget| counter| timer| tracker)?"):
        visible = m[1] in ("show", "bring back", "bring up", "put up")
        if m[2] in ("chat message", "message") and not visible:
            return {"type": "chat.unfeature"}
        titles = {w["title"]: w["id"] for w in core.store.widgets.values()}
        if len(titles) == len(core.store.widgets):        # two widgets with one name: not certain
            title = pick(m[2], list(titles))
            if title:
                return {"type": "widget.update", "id": titles[title], "visible": visible}
        return None

    if m := whole(r"(?:remind me )?in " + NUMBER + r" (minute|minutes|min|mins|hour|hours) remind me (?:to |about |that )?(.+)") or \
            whole(r"remind me in " + NUMBER + r" (minute|minutes|min|mins|hour|hours) (?:to |about |that )?(.+)"):
        minutes = number(m[1]) * (60 if m[2].startswith("hour") else 1)
        return {"type": "reminder.add", "minutes": minutes, "text": _original_tail(text, m[3])}

    if whole(r"am i (?:ready|good|set|all set)(?: to go live| to stream| to go)?|(?:run|do) (?:the |a |my )?(?:pre ?stream |stream )?(?:check|checklist)|pre ?stream check(?:list)?"):
        return {"type": "check.stream"}
    return None


def _original_tail(text: str, tail: str) -> str:
    """The reminder's words with their original capitals, where they can be found in what was said."""
    words = tail.split()
    found = re.search(r"\W+".join(re.escape(w) for w in words) + r"\W*$", text, re.IGNORECASE)
    return re.sub(r"\s+", " ", found.group(0)).strip(" .!?,") if found else tail
