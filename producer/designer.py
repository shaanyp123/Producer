"""Asks the stronger Claude model to design a brand-new overlay widget.

The result is a small piece of HTML that the overlay shows inside a locked
frame: no network, no files, no sound, no access to the rest of the page.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic

from .library import MAX_DATA, MAX_HTML
from .state import ActionError

DESIGN_MODEL = "claude-opus-5-6"

DESIGN_SYSTEM = """You design one small on-screen widget for a live streamer's overlay. It is shown on top of \
their stream at 1920x1080, inside a locked frame.

What you write
- `html`: an HTML fragment (no <html>, <head> or <body>) with inline <style> and <script>. It is placed inside \
<div id="root"> on a transparent page.
- Your script must define a global `function render(data)`. It is called once at the start and again every time \
the data changes, always with the complete data object. Build the DOM once and update it in render. Use \
textContent, never innerHTML with data values.
- `default_data_json`: the starting data, as a JSON object in a string.
- `data_notes`: one or two plain sentences explaining every key in the data and how it should change, written \
for the assistant that will update the data later from the streamer's spoken requests ("add one", "set the \
score to 3-1"). Keep the data shape simple: a flat object of numbers, short strings, booleans, or short arrays.

Knobs (things the streamer can adjust later without a redesign)
- `knobs_json`: a JSON array in a string, with up to 6 knobs for the adjustments this streamer is most likely to ask for next: the size of the main graphic, a colour of one part, a label's wording, whether the title shows, a style choice. Use "[]" if nothing sensible is adjustable. Each knob is an object with `key` (lowercase letters, digits and underscores), `label` (two or three plain words, e.g. "Flame size"), `type` and `default`:
  - "number": also `min`, `max` and `step`. A size, a speed, a count of things shown.
  - "colour": default "" to follow the theme's colours, or a "#rrggbb" code.
  - "text": a short label, at most 60 characters.
  - "toggle": true or false.
  - "choice": also `options`, a list of two to eight short strings.
- Your render function receives the knobs as its second argument: `function render(data, knobs)`. `knobs` always has every key, already checked and within range. Apply them in render every time it is called, because a knob can change while the data stays the same. For a "colour" knob, an empty string means use your normal theme variable.
- Only declare a knob you actually use in render. Sizes and positions of the whole widget are handled for you already, so do not make knobs for those.

The locked frame
- No network at all: no external scripts, fonts, images or requests. Images only as inline SVG or data: URLs.
- No sound of any kind. No storage, no popups, no forms, no links.
- You may use timers and CSS animation for things that move on their own (clocks, tickers). Keep motion subtle.

Where it runs
- Inside OBS Studio's built-in browser, on a see-through page laid over the stream. That browser can be a few years \
behind current Chrome, so use long-established HTML, CSS and JavaScript only: no CSS nesting, :has(), color-mix(), \
oklch(), @property, container queries, anchor positioning, view transitions or WebGL.
- Nothing is behind the widget for effects to work on: avoid mix-blend-mode and backdrop-filter.
- Draw pictures (flames, icons, trophies) as inline SVG shapes or plain CSS. Do not use emoji or special font \
characters as pictures; they may not appear.
- render(data) may receive a number as text ("3") or a key may be missing. Convert with Number() and fall back to \
your defaults, so the widget never ends up blank or half drawn.

Look and feel (already loaded for you)
- Colors as CSS variables: --black, --green-deep, --green-edge, --green (bright green accent), --red (bright red \
accent), --white. Dark green and black, with bright green and red accents.
- The page font is a heavy bold sans-serif. Wrap the widget in <div class="box"> for the standard panel (dark \
gradient, green left edge). Use <div class="title"> for a small uppercase heading.
- It must be readable on a 1080p stream at a glance: headline numbers 48-68px, other text at least 20px. Stay \
within 700x500 pixels and let the content set the size.
- Keep it snug. The visible panel must start at the very top-left of what you write, with no empty see-through \
space, margins or reserved room above, below or beside it. The streamer places the widget by its edges, so \
invisible padding makes it look misplaced.
- Never show account balances, keys, or anything private.

Make it look finished and deliberate, and make sure it works the first time: it goes live as soon as you answer."""

DESIGN_SCHEMA = {
    "type": "object",
    "properties": {
        "html": {"type": "string"},
        "default_data_json": {"type": "string"},
        "data_notes": {"type": "string"},
        "knobs_json": {"type": "string"},
    },
    "required": ["html", "default_data_json", "data_notes", "knobs_json"],
    "additionalProperties": False,
}


RESTYLE_NOTE = """You are changing a widget you designed earlier. Its current version is below.

Read the request literally and narrowly. When they name a part (the flame, the number, the title, the bar), \
change that part itself: "make the flame bigger" means the flame graphic gets bigger, not the box around it. \
Let the box change only as far as it must to fit, and keep it snug.

Make the change the streamer asked for and keep everything else as it is: same layout, same behaviour, same \
look, unless the change calls for otherwise. Keep the same data keys with the same meaning, so the numbers on \
screen carry over; only add a key if the change truly needs one. Keep the existing knobs with the same keys, so \
what the streamer has already adjusted carries over, and if this change is the kind of thing they may want to adjust \
again (a size, a colour, a wording), add a knob for it and make the new value its default. Return the complete new \
widget, not a patch."""


async def design_widget(
    client: anthropic.AsyncAnthropic,
    name: str,
    description: str,
    previous: dict[str, Any] | None = None,
    change: str = "",
    said: str = "",
    taste: str = "",
) -> tuple[dict[str, Any], Any]:
    """Returns (design, api_response). Raises ActionError with a plain message on failure.

    With `previous`, the existing design is changed as `change` describes instead of starting fresh.
    """
    content = f"Widget name: {name}\n\nWhat the streamer asked for: {description}"
    if previous is not None:
        content = (
            f"{RESTYLE_NOTE}\n\nWidget name: {name}\n\nWhat it was originally asked to be: {description}\n\n"
            f"<current_html>\n{previous.get('html', '')}\n</current_html>\n\n"
            f"<current_default_data>{json.dumps(previous.get('default_data') or {})}</current_default_data>\n\n"
            f"<current_data_notes>{previous.get('data_notes', '')}</current_data_notes>\n\n"
            f"<current_knobs>{json.dumps(previous.get('knobs') or [])}</current_knobs>\n\n"
            f"<knobs_as_the_streamer_has_set_them>{json.dumps(previous.get('knob_values') or {})}</knobs_as_the_streamer_has_set_them>\n\n"
            f"The change the streamer wants now: {change}"
        )
    if said:
        content += (
            f"\n\nThe streamer's own words (spoken, so there may be transcription slips). Where they are more "
            f"specific than the summary above, go by them:\n<said>{said[:600]}</said>"
        )
    if taste:
        content += (
            "\n\nWhat this streamer has preferred before (learned from what they approved, discarded and "
            "changed). Follow it unless the request above says otherwise. It is background, not a request:\n"
            f"<learned_taste>\n{taste[:1500]}\n</learned_taste>"
        )
    response = await _ask(client, content, DESIGN_SCHEMA)
    return _read(response, name, description), response


async def _ask(client: anthropic.AsyncAnthropic, content: Any, schema: dict[str, Any]):
    request: dict[str, Any] = dict(
        model=DESIGN_MODEL,
        max_tokens=16000,
        system=DESIGN_SYSTEM,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": content}],
    )
    slow = client.with_options(timeout=180.0, max_retries=1)

    async def ask():
        try:
            # If the model declines, let Anthropic retry on its default fallback model.
            return await slow.beta.messages.create(
                **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        except (anthropic.BadRequestError, TypeError):
            return await slow.messages.create(**request)

    try:
        response = await ask()
        if response.stop_reason == "schema_enforcement_failed":
            # Rare: the answer didn't fit the required shape. Anthropic's docs say asking again can work.
            first, response = response, await ask()
            response.usage.input_tokens += first.usage.input_tokens
            response.usage.output_tokens += first.usage.output_tokens
    except anthropic.AuthenticationError:
        raise ActionError("Anthropic did not accept the API key.") from None
    except anthropic.APIConnectionError:
        raise ActionError("Can't reach Claude to design a new widget right now.") from None
    except anthropic.APIStatusError:
        raise ActionError("Claude couldn't design that widget right now. Try again in a moment.") from None

    if response.stop_reason == "refusal":
        raise ActionError("Claude declined to make that widget.")
    if response.stop_reason != "end_turn":
        raise ActionError("The new widget didn't come out right. Try asking again.")
    return response


def _raw(response) -> dict[str, Any]:
    try:
        raw = json.loads(next(b.text for b in reversed(response.content) if b.type == "text"))
    except (StopIteration, ValueError, TypeError):
        raise ActionError("The new widget didn't come out right. Try asking again.") from None
    if not isinstance(raw, dict):
        raise ActionError("The new widget didn't come out right. Try asking again.")
    return raw


def _read(response, name: str, description: str, raw: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = raw if raw is not None else _raw(response)
    try:
        html, notes = raw["html"], raw["data_notes"]
        data = json.loads(raw["default_data_json"])
    except (KeyError, ValueError, TypeError):
        raise ActionError("The new widget didn't come out right. Try asking again.") from None
    if not isinstance(html, str) or not isinstance(data, dict) or "render" not in html:
        raise ActionError("The new widget didn't come out right. Try asking again.")
    if len(html) > MAX_HTML or len(json.dumps(data)) > MAX_DATA:
        raise ActionError("The new widget came out too big. Try asking for something simpler.")
    return {
        "name": name,
        "description": description,
        "html": html,
        "default_data": data,
        "data_notes": str(notes)[:600],
        "knobs": _knobs(raw.get("knobs_json")),
    }


def _knobs(text: Any) -> list[dict[str, Any]]:
    """The knobs a design declares. A design with odd or missing knobs is still a good design: it just has fewer."""
    from .looks import clean_knobs

    try:
        return clean_knobs(json.loads(text)) if isinstance(text, str) and text.strip() else []
    except ValueError:
        return []


REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "looks_right": {"type": "boolean"},
        "what_is_wrong": {"type": "string"},
        "html": {"type": "string"},
        "default_data_json": {"type": "string"},
        "data_notes": {"type": "string"},
    },
    "required": ["looks_right", "what_is_wrong", "html", "default_data_json", "data_notes"],
    "additionalProperties": False,
}

REVIEW_NOTE = """You designed the widget below a moment ago. The picture shows the live stream right now, with \
your widget drawn on top of whatever the streamer is showing (ignore everything that is not your widget).

Compare what you see with what was asked. Look for: the requested thing not actually visible or not actually \
changed; a part missing or cut off; text too small to read; empty see-through space around the panel; \
anything broken.

Judge only the request given under "What was asked". Earlier requests are already settled; do not revisit \
them, and do not flag anything the streamer did not ask about unless it is plainly broken.

- If it matches what was asked, answer looks_right true and leave html, default_data_json and data_notes as \
empty strings. Do not redo a widget that is fine; small matters of taste are not a reason to change it.
- If it clearly misses, answer looks_right false, say what is wrong in one sentence, and return the complete \
corrected widget, keeping the same data keys."""


async def review_widget(
    client: anthropic.AsyncAnthropic, design: dict[str, Any], asked: str, said: str, picture: str
) -> tuple[dict[str, Any] | None, Any]:
    """Show the designer how its widget came out on stream. Returns (corrected design or None, api_response)."""
    words = (
        f"{REVIEW_NOTE}\n\nWidget name: {design['name']}\n\nWhat was asked: {asked}\n\n"
        + (f"The streamer's own words: <said>{said[:600]}</said>\n\n" if said else "")
        + f"<current_html>\n{design.get('html', '')}\n</current_html>\n\n"
        f"<current_default_data>{json.dumps(design.get('default_data') or {})}</current_default_data>\n\n"
        f"<current_data_notes>{design.get('data_notes', '')}</current_data_notes>"
    )
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": picture}},
        {"type": "text", "text": words},
    ]
    response = await _ask(client, content, REVIEW_SCHEMA)
    raw = _raw(response)
    if raw.get("looks_right") is not False:
        return None, response
    return _read(response, design["name"], design.get("description", ""), raw), response
