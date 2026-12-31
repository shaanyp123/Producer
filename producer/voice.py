"""Push-to-talk: a global hotkey, the microphone, and speech-to-text on this PC.

- For commands, audio is only kept while the talk key is held (plus a split
  second before, so the first word isn't clipped).
- Background listening runs only while a tracker exists and the switch is on.
  It collects one sentence at a time, turns it into text and discards the audio.
  Otherwise everything the microphone hears is thrown away at once.
- Speech is turned into text locally. Audio never leaves this PC and is never
  saved to disk.
- This file only ever opens the microphone. It never plays any sound.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
import warnings
from collections import deque
from typing import Any, Awaitable, Callable

from .config import Config

SAMPLE_RATE = 16000
PRE_ROLL_SECONDS = 0.3
MIN_SECONDS = 0.35
log = logging.getLogger("producer.voice")

MAX_SECONDS = 90  # the longest one request can be while the key is held
MOUSE_BUTTONS = ("x1", "x2", "middle")
SENTENCE_GAP = 0.8   # seconds of quiet that end a sentence in background listening
SENTENCE_MIN = 0.5   # seconds of actual speech needed to bother transcribing
SENTENCE_MAX = 15
MAX_BACKGROUND_JOBS = 2
BACKGROUND_MODEL = "base.en"  # background listening stays on the light model, since it runs all the time
SPEECH_MODELS = {             # choices for the talk key, with the size of the one-time download
    "base.en": "Fast (150 MB)",
    "small.en": "More accurate (500 MB)",
    "medium.en": "Most accurate, slowest (1.5 GB)",
}


def key_label(key_id: str | None) -> str:
    """A readable name for a saved key, e.g. 'F9', 'Mouse side button 2'."""
    if not key_id:
        return "not set"
    if key_id.startswith("mouse:"):
        name = key_id[6:]
        return {"x1": "Mouse side button 1", "x2": "Mouse side button 2", "middle": "Middle mouse button"}.get(name, name)
    if key_id.startswith("vk"):
        code = int(key_id[2:])
        if 48 <= code <= 57 or 65 <= code <= 90:
            return chr(code)
        if 96 <= code <= 105:
            return f"Numpad {code - 96}"
        return f"Key {code}"
    return key_id.replace("_", " ").title()


# Windows key numbers for keys that have names, so the key's real state can be read directly.
_WINDOWS_KEYS = {
    "scroll_lock": 0x91, "pause": 0x13, "caps_lock": 0x14, "num_lock": 0x90, "insert": 0x2D, "home": 0x24,
    "end": 0x23, "page_up": 0x21, "page_down": 0x22, "delete": 0x2E, "print_screen": 0x2C, "menu": 0x5D,
    "space": 0x20, "tab": 0x09, "alt": 0x12, "alt_l": 0xA4, "alt_r": 0xA5, "alt_gr": 0xA5, "ctrl": 0x11,
    "ctrl_l": 0xA2, "ctrl_r": 0xA3, "shift": 0x10, "shift_l": 0xA0, "shift_r": 0xA1,
    "mouse:x1": 0x05, "mouse:x2": 0x06, "mouse:middle": 0x04,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
}


def physically_down(key: str | None) -> bool | None:
    """Ask Windows whether a key is held right now. None if that can't be told (other systems, unknown keys)."""
    if not key:
        return None
    code = _WINDOWS_KEYS.get(key) or (int(key[2:]) if key.startswith("vk") and key[2:].isdigit() else None)
    if code is None:
        return None
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000)
    except Exception:
        return None


def key_id(key: Any) -> str | None:
    """Turn a pynput key into a short name we can save."""
    name = getattr(key, "name", None)
    if name:
        return str(name)
    vk = getattr(key, "vk", None)
    if vk:
        return f"vk{int(vk)}"
    char = getattr(key, "char", None)
    return f"vk{ord(char.upper())}" if char and len(char) == 1 and char.isalnum() else None


class Voice:
    def __init__(
        self,
        config: Config,
        on_speech: Callable[[str], Awaitable[Any]],
        on_action: Callable[[dict[str, Any]], Awaitable[Any]],
        on_change: Callable[[], Awaitable[Any]],
        hints: Callable[[], str] = lambda: "",
        on_overheard: Callable[[str], Awaitable[Any]] | None = None,
    ) -> None:
        self.config = config
        self.on_speech = on_speech
        self.on_action = on_action
        self.on_change = on_change
        self.hints = hints
        self.on_overheard = on_overheard or (lambda text: asyncio.sleep(0))
        # True while a tracker exists and the always-listen switch is on.
        self.background_on = False
        self._sentence: dict[str, Any] | None = None
        self._room_noise = 0.003
        self._background_jobs = 0
        self.loop: asyncio.AbstractEventLoop | None = None

        self.state = "idle"  # idle | listening | transcribing
        self.hotkeys_problem: str | None = "Starting…"
        self.mic_problem: str | None = "Starting…"
        self.model_problem: str | None = "Starting…"
        self.microphone: str | None = None
        self.microphones: list[str] = []
        self.capture: dict[str, Any] | None = None  # waiting for a key press to assign
        self.level = 0.0  # how loud the mic is right now (0..1); volume only, no words

        self._held: set[str] = set()
        # Some keys (Scroll Lock among them) and some keyboards report "released" while the key
        # is still held. So a release only counts once the key has really been up this long.
        self.release_grace = 0.25
        self._release_watch = False
        # Windows can silently stop telling a program about key presses if the program was slow
        # to answer once, and gives no sign that it has. So the talk key's real state is also
        # checked directly, many times a second: a press or release Windows never reported is
        # still noticed, and the key listener is started afresh.
        self.key_check = 0.03            # seconds between direct checks; 0 switches them off
        self.missed_wait = 0.15          # how long a press may go unreported before it is taken as missed
        self.missed_keys = 0             # presses and releases noticed only by checking directly
        self._listeners: list[Any] = []
        self._listeners_started = 0.0
        self._key_events = 0
        # How the last request was recorded, shown in the panel to help spot a misbehaving key.
        self.last_hold: dict[str, Any] | None = None
        self._false_releases = 0
        self._recording = False
        self._chunks: list[Any] = []
        self._pre_roll: deque = deque()
        self._pre_roll_samples = 0
        self._record_started = 0.0
        self._stream = None
        self._model = None           # for the talk key
        self._background_model = None  # for background listening
        self._sd = None
        self._np = None
        self._lock = threading.Lock()

    # ---- what the control panel sees ---------------------------------------

    def view(self) -> dict[str, Any]:
        keys = self.config["counter_keys"]
        return {
            "state": self.state,
            "always_listen": bool(self.config["always_listen"]),
            "background_on": self.background_on,
            "talk_key": key_label(self.config["talk_key"]),
            "talk_key_set": bool(self.config["talk_key"]),
            "talk_mode": self.config["talk_mode"],
            "last_hold": self.last_hold,
            "capturing": self.capture["what"] if self.capture else None,
            "capturing_for": (self.capture or {}).get("action"),
            "counter_keys": [{"key": k, "label": key_label(k), **v} for k, v in keys.items()],
            "microphone": self.microphone,
            "microphones": self.microphones,
            "speech_model": self.config["speech_model"],
            "speech_models": SPEECH_MODELS,
            "problems": [p for p in (self.hotkeys_problem, self.mic_problem, self.model_problem) if p],
            "ready": not (self.hotkeys_problem or self.mic_problem or self.model_problem),
        }

    def _notify(self) -> None:
        if self.loop:
            asyncio.run_coroutine_threadsafe(self.on_change(), self.loop)

    # ---- starting up --------------------------------------------------------

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._start_hotkeys()
        if self.key_check and not self.hotkeys_problem:
            threading.Thread(target=self._watch_talk_key, daemon=True).start()
        self._start_microphone()
        await self.on_change()
        # Loading the speech model can take a while (first run downloads it).
        await self.loop.run_in_executor(None, self._load_model)
        await self.on_change()

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard, mouse

            for old in self._listeners:
                try:
                    old.stop()
                except Exception:
                    pass
            self._listeners = [
                keyboard.Listener(on_press=self._key_down, on_release=self._key_up, daemon=True),
                mouse.Listener(on_click=self._mouse_click, daemon=True),
            ]
            for listener in self._listeners:
                listener.start()
            self._listeners_started = time.monotonic()
            self.hotkeys_problem = None
        except Exception:
            log.warning("The key listener would not start", exc_info=True)
            self.hotkeys_problem = "Hotkeys aren't available on this computer."

    def _watch_talk_key(self) -> None:
        """Runs for as long as Producer does: checks the talk key's real state directly."""
        was_down = False
        changed_at = time.monotonic()
        events_then = 0
        settled = True
        while self.key_check:
            time.sleep(self.key_check)
            key = self.config["talk_key"]
            down = None if self.capture else physically_down(key)
            if down is None:        # no talk key yet, one being chosen, or a key Windows can't be asked about
                was_down, settled = False, True
                continue
            now = time.monotonic()
            if down != was_down:
                was_down, changed_at, events_then, settled = down, now, self._key_events, False
                continue
            if settled:
                continue
            waited = now - changed_at
            if down and waited >= self.missed_wait:
                settled = True
                if key not in self._held and self._key_events == events_then:
                    self._missed(key, pressed=True)      # held down, and nothing was ever reported
            elif not down and waited >= max(self.missed_wait, self.release_grace):
                settled = True
                if key in self._held:
                    self._missed(key, pressed=False)     # let go, and nothing was ever reported

    def _missed(self, key: str, pressed: bool) -> None:
        self.missed_keys += 1
        if pressed:
            self._down(key)
        else:
            self._held.discard(key)
            if self.config["talk_mode"] != "tap":
                self._stop_talking("key released (Windows didn't report it; noticed by checking the key)")
        # Reports stopped arriving, so the listener is started afresh. Counter keys rely on it too.
        if time.monotonic() - self._listeners_started > 10:
            self._start_hotkeys()
        self._notify()

    def _start_microphone(self) -> None:
        try:
            import numpy as np
            import sounddevice as sd

            self._np, self._sd = np, sd
        except Exception:
            log.warning("The microphone parts would not load", exc_info=True)
            self.mic_problem = "The microphone parts didn't install. Run start.bat again with internet."
            return
        self.open_microphone(self.config["microphone"])

    def _input_devices(self) -> dict[str, int]:
        sd = self._sd
        host = sd.default.hostapi
        devices = {}
        for index, device in enumerate(sd.query_devices()):
            if device["max_input_channels"] > 0 and device["hostapi"] == host:
                devices.setdefault(device["name"], index)
        return devices

    def open_microphone(self, wanted: str | None) -> None:
        """Open the chosen microphone, the Yeti if there is one, or Windows' default."""
        if self._sd is None:
            return
        try:
            if self._stream is not None:
                self._stream.close()
                self._stream = None
            devices = self._input_devices()
            self.microphones = list(devices)
            name = wanted if wanted in devices else next((n for n in devices if "yeti" in n.lower()), None)
            self._stream = self._sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                device=devices[name] if name else None,
                callback=self._audio,
            )
            self._stream.start()
            self.microphone = name or "Windows default microphone"
            self.mic_problem = None
        except Exception:
            log.warning("The microphone would not open", exc_info=True)
            self.microphone = None
            self.mic_problem = "Can't open the microphone. Check it is plugged in, then pick it below."

    async def change_model(self, name: str) -> None:
        if name not in SPEECH_MODELS:
            raise ValueError("Unknown speech model.")
        self.config.set("speech_model", name)
        if self.loop:
            await self.loop.run_in_executor(None, self._load_model)
            await self.on_change()

    def _load_model(self) -> None:
        name = self.config["speech_model"] if self.config["speech_model"] in SPEECH_MODELS else BACKGROUND_MODEL
        size = SPEECH_MODELS[name].split("(")[-1].rstrip(")")
        self.model_problem = f"Getting the speech model ready (the first time downloads about {size})…"
        self._notify()
        try:
            # Quiet two harmless download notices so the Producer window stays readable.
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            warnings.filterwarnings("ignore", module="huggingface_hub")
            logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
            from faster_whisper import WhisperModel

            cores = os.cpu_count() or 2
            if self._background_model is None:
                self._background_model = WhisperModel(
                    BACKGROUND_MODEL, device="cpu", compute_type="int8", cpu_threads=min(4, cores)
                )
            if name == BACKGROUND_MODEL:
                self._model = self._background_model
            else:
                # Only runs for the second or two after you let go of the talk key, so it may use more threads.
                self._model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=min(6, cores))
            self.model_problem = None
        except Exception:
            log.warning("The speech model would not load", exc_info=True)
            self.model_problem = "The speech model couldn't load. Check your internet and restart Producer."

    # ---- microphone ---------------------------------------------------------

    def _audio(self, indata, frames, time_info, status) -> None:
        """Called by the sound system many times a second with fresh microphone audio."""
        np = self._np
        loudness = float(np.sqrt(np.mean(np.square(indata))))
        self.level = min(1.0, loudness * 8)
        too_long, sentence = False, None
        with self._lock:
            if self._recording:
                self._chunks.append(indata.copy())
                too_long = time.monotonic() - self._record_started > MAX_SECONDS
            else:
                sentence = self._background_step(indata, frames, loudness)
                # Keep only the last split second, so the first word isn't cut off.
                self._pre_roll.append(indata.copy())
                self._pre_roll_samples += frames
                while self._pre_roll_samples - len(self._pre_roll[0]) > PRE_ROLL_SECONDS * SAMPLE_RATE:
                    self._pre_roll_samples -= len(self._pre_roll.popleft())
        if too_long:
            self._stop_talking("90 second limit")
        if sentence is not None and self._background_jobs < MAX_BACKGROUND_JOBS:
            self._background_jobs += 1
            asyncio.run_coroutine_threadsafe(self._overheard(sentence), self.loop)

    def _background_step(self, indata, frames, loudness):
        """Background listening for trackers: collect one spoken sentence at a time.

        Only runs while `background_on` is set (a tracker exists and the switch
        is on). Otherwise nothing is collected at all.
        """
        if not self.background_on or self.model_problem:
            self._sentence = None
            return None
        speaking = loudness > max(0.008, self._room_noise * 3)
        if not speaking:
            self._room_noise = 0.95 * self._room_noise + 0.05 * loudness
        sentence = self._sentence
        if sentence is None:
            if not speaking:
                return None
            sentence = self._sentence = {"chunks": list(self._pre_roll), "spoken": 0, "quiet": 0, "total": 0}
        sentence["chunks"].append(indata.copy())
        sentence["total"] += frames
        if speaking:
            sentence["spoken"] += frames
            sentence["quiet"] = 0
        else:
            sentence["quiet"] += frames
        if sentence["quiet"] < SENTENCE_GAP * SAMPLE_RATE and sentence["total"] < SENTENCE_MAX * SAMPLE_RATE:
            return None
        self._sentence = None
        if sentence["spoken"] < SENTENCE_MIN * SAMPLE_RATE:
            return None  # a cough or a click, not a sentence
        return self._np.concatenate(sentence["chunks"])[:, 0]

    async def _overheard(self, audio) -> None:
        try:
            text = await self.loop.run_in_executor(None, lambda: self.transcribe(audio, quiet_filter=True))
            if len(text.split()) >= 3:
                await self.on_overheard(text)
        except Exception:
            pass
        finally:
            self._background_jobs -= 1

    def _start_talking(self) -> None:
        if self.mic_problem or self.model_problem or self.state != "idle":
            return
        with self._lock:
            self._chunks = list(self._pre_roll)
            self._sentence = None  # a command is not counted by trackers
            self._recording = True
            self._record_started = time.monotonic()
        self.state = "listening"
        self._notify()

    def _stop_talking(self, why: str = "key released") -> None:
        with self._lock:
            if not self._recording:
                return
            self._recording = False
            self.last_hold = {
                "seconds": round(time.monotonic() - self._record_started, 1),
                "ended_by": why,
                "false_releases": self._false_releases,
                "missed_keys": self.missed_keys,
            }
            self._false_releases = 0
            chunks, self._chunks = self._chunks, []
            self._pre_roll.clear()
            self._pre_roll_samples = 0
        audio = self._np.concatenate(chunks)[:, 0] if chunks else self._np.zeros(0, dtype="float32")
        if len(audio) < (MIN_SECONDS + PRE_ROLL_SECONDS) * SAMPLE_RATE:
            self.state = "idle"  # a tap, not a request
            self._notify()
            return
        self.state = "transcribing"
        self._notify()
        asyncio.run_coroutine_threadsafe(self._transcribe_and_send(audio), self.loop)

    async def _transcribe_and_send(self, audio) -> None:
        try:
            text = await self.loop.run_in_executor(None, self.transcribe, audio)
        except Exception:
            log.warning("Turning speech into text failed", exc_info=True)   # the error only; never what was said
            text = ""
        self.state = "idle"
        await self.on_change()
        await self.on_speech(text)

    def transcribe(self, audio, quiet_filter: bool = False) -> str:
        """Speech to text, on this PC."""
        model = self._background_model if quiet_filter else self._model

        def run(skip_silence: bool) -> str:
            segments, _ = model.transcribe(
                audio,
                language="en",
                beam_size=1 if quiet_filter else 5,
                condition_on_previous_text=False,
                initial_prompt=self.hints() or None,
                # Cut out the silent stretches first. Without this, a pause to think
                # can make the speech-to-text decide the request has ended.
                vad_filter=skip_silence,
                vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300} if skip_silence else None,
            )
            return " ".join(segment.text.strip() for segment in segments).strip()

        text = run(True)
        if not text and not quiet_filter:
            text = run(False)  # a very short or quiet request the silence check missed
        return text

    # ---- keys ---------------------------------------------------------------

    def _key_down(self, key: Any) -> None:
        self._down(key_id(key))

    def _key_up(self, key: Any) -> None:
        self._up(key_id(key))

    def _mouse_click(self, x: int, y: int, button: Any, pressed: bool) -> None:
        name = getattr(button, "name", "")
        if name in MOUSE_BUTTONS:
            (self._down if pressed else self._up)(f"mouse:{name}")

    def _down(self, key: str | None) -> None:
        if key == self.config["talk_key"]:
            self._key_events += 1
        if not key or key in self._held:  # ignore auto-repeat while held
            return
        self._held.add(key)
        if self.capture:
            self._assign(key)
        elif key == self.config["talk_key"]:
            if self.config["talk_mode"] == "tap" and self._recording:
                self._stop_talking("second tap")
            else:
                self._start_talking()
        elif key in self.config["counter_keys"]:
            entry = self.config["counter_keys"][key]
            action = {"type": "counter.add", "id": entry["id"], "item": entry["item"], "delta": entry["delta"]}
            asyncio.run_coroutine_threadsafe(self.on_action(action), self.loop)

    def _up(self, key: str | None) -> None:
        if not key:
            return
        if key == self.config["talk_key"]:
            self._key_events += 1
        self._held.discard(key)
        if key != self.config["talk_key"] or self.config["talk_mode"] == "tap":
            return
        if not self.release_grace:
            self._stop_talking()
        elif self._recording and not self._release_watch:
            self._release_watch = True
            threading.Thread(target=self._wait_for_real_release, args=(key,), daemon=True).start()

    def _wait_for_real_release(self, key: str) -> None:
        """Stop listening only when the talk key has truly been up for a moment."""
        step = 0.05
        up_for = 0.0
        counted = False
        try:
            while self._recording and up_for < self.release_grace:
                time.sleep(step)
                held = key in self._held or physically_down(key) is True
                if held and not counted:
                    counted = True
                    self._false_releases += 1  # "released" was reported, but the key is still down
                up_for = 0.0 if held else up_for + step
        finally:
            self._release_watch = False
        self._stop_talking()

    # ---- choosing keys ------------------------------------------------------

    def begin_capture(self, what: str, action: dict[str, Any] | None = None) -> None:
        """The next key pressed becomes the talk key, or a counter's key."""
        self.capture = {"what": what, "action": action}

    def cancel_capture(self) -> None:
        self.capture = None

    def _assign(self, key: str) -> None:
        capture, self.capture = self.capture, None
        if key != "esc":
            counter_keys = {k: v for k, v in self.config["counter_keys"].items() if k != key}
            if capture["what"] == "talk":
                self.config.set("counter_keys", counter_keys)
                self.config.set("talk_key", key)
            else:
                if key == self.config["talk_key"]:
                    self.config.set("talk_key", None)
                counter_keys[key] = capture["action"]
                self.config.set("counter_keys", counter_keys)
        self._notify()

    def clear_counter_key(self, key: str) -> None:
        self.config.set("counter_keys", {k: v for k, v in self.config["counter_keys"].items() if k != key})

    def forget_widget(self, widget_ids: set[str]) -> None:
        """Drop counter keys that point at widgets which no longer exist."""
        keys = self.config["counter_keys"]
        kept = {k: v for k, v in keys.items() if v["id"] in widget_ids}
        if len(kept) != len(keys):
            self.config.set("counter_keys", kept)
