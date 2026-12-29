"""Push-to-talk: a global hotkey, the microphone, and speech-to-text on this PC.

- Audio is only kept while the talk key is held (plus a split second before,
  so the first word isn't clipped). Everything else is thrown away at once.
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
MAX_SECONDS = 30
MOUSE_BUTTONS = ("x1", "x2", "middle")
SPEECH_MODEL = os.environ.get("PRODUCER_SPEECH_MODEL", "base.en")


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
    ) -> None:
        self.config = config
        self.on_speech = on_speech
        self.on_action = on_action
        self.on_change = on_change
        self.hints = hints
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
        self._recording = False
        self._chunks: list[Any] = []
        self._pre_roll: deque = deque()
        self._pre_roll_samples = 0
        self._record_started = 0.0
        self._stream = None
        self._model = None
        self._sd = None
        self._np = None
        self._lock = threading.Lock()

    # ---- what the control panel sees ---------------------------------------

    def view(self) -> dict[str, Any]:
        keys = self.config["counter_keys"]
        return {
            "state": self.state,
            "talk_key": key_label(self.config["talk_key"]),
            "talk_key_set": bool(self.config["talk_key"]),
            "capturing": self.capture["what"] if self.capture else None,
            "capturing_for": (self.capture or {}).get("action"),
            "counter_keys": [{"key": k, "label": key_label(k), **v} for k, v in keys.items()],
            "microphone": self.microphone,
            "microphones": self.microphones,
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
        self._start_microphone()
        await self.on_change()
        # Loading the speech model can take a while (first run downloads it).
        await self.loop.run_in_executor(None, self._load_model)
        await self.on_change()

    def _start_hotkeys(self) -> None:
        try:
            from pynput import keyboard, mouse

            keyboard.Listener(on_press=self._key_down, on_release=self._key_up, daemon=True).start()
            mouse.Listener(on_click=self._mouse_click, daemon=True).start()
            self.hotkeys_problem = None
        except Exception:
            self.hotkeys_problem = "Hotkeys aren't available on this computer."

    def _start_microphone(self) -> None:
        try:
            import numpy as np
            import sounddevice as sd

            self._np, self._sd = np, sd
        except Exception:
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
            self.microphone = None
            self.mic_problem = "Can't open the microphone. Check it is plugged in, then pick it below."

    def _load_model(self) -> None:
        self.model_problem = "Getting the speech model ready (the first time downloads about 150 MB)…"
        self._notify()
        try:
            # Quiet two harmless download notices so the Producer window stays readable.
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            warnings.filterwarnings("ignore", module="huggingface_hub")
            logging.getLogger("huggingface_hub").setLevel(logging.ERROR)
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                SPEECH_MODEL, device="cpu", compute_type="int8", cpu_threads=min(4, os.cpu_count() or 2)
            )
            self.model_problem = None
        except Exception:
            self.model_problem = "The speech model couldn't load. Check your internet and restart Producer."

    # ---- microphone ---------------------------------------------------------

    def _audio(self, indata, frames, time_info, status) -> None:
        """Called by the sound system many times a second with fresh microphone audio."""
        np = self._np
        self.level = float(min(1.0, np.sqrt(np.mean(np.square(indata))) * 8))
        with self._lock:
            if self._recording:
                self._chunks.append(indata.copy())
                too_long = time.monotonic() - self._record_started > MAX_SECONDS
            else:
                # Keep only the last split second, so the first word isn't cut off.
                self._pre_roll.append(indata.copy())
                self._pre_roll_samples += frames
                while self._pre_roll_samples - len(self._pre_roll[0]) > PRE_ROLL_SECONDS * SAMPLE_RATE:
                    self._pre_roll_samples -= len(self._pre_roll.popleft())
                too_long = False
        if too_long:
            self._stop_talking()

    def _start_talking(self) -> None:
        if self.mic_problem or self.model_problem or self.state != "idle":
            return
        with self._lock:
            self._chunks = list(self._pre_roll)
            self._recording = True
            self._record_started = time.monotonic()
        self.state = "listening"
        self._notify()

    def _stop_talking(self) -> None:
        with self._lock:
            if not self._recording:
                return
            self._recording = False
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
            text = ""
        self.state = "idle"
        await self.on_change()
        await self.on_speech(text)

    def transcribe(self, audio) -> str:
        """Speech to text, on this PC."""
        segments, _ = self._model.transcribe(
            audio,
            language="en",
            beam_size=1,
            condition_on_previous_text=False,
            initial_prompt=self.hints() or None,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()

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
        if not key or key in self._held:  # ignore auto-repeat while held
            return
        self._held.add(key)
        if self.capture:
            self._assign(key)
        elif key == self.config["talk_key"]:
            self._start_talking()
        elif key in self.config["counter_keys"]:
            entry = self.config["counter_keys"][key]
            action = {"type": "counter.add", "id": entry["id"], "item": entry["item"], "delta": entry["delta"]}
            asyncio.run_coroutine_threadsafe(self.on_action(action), self.loop)

    def _up(self, key: str | None) -> None:
        if not key:
            return
        self._held.discard(key)
        if key == self.config["talk_key"]:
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
