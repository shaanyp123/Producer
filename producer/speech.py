"""The engines that turn speech into text on this PC. Audio never leaves it.

Two kinds, chosen in the control panel:

- Whisper (three sizes). What Producer has always used.
- Parakeet. A different kind of engine that is both quicker and more accurate
  on an ordinary processor: ten seconds of speech takes about a third of a
  second, and it stays silent on silence instead of inventing words. It is a
  bigger one-time download, it can't be given hints about your vocabulary
  (Producer puts right what it knows you mishear afterwards instead), and it
  tends to write numbers as words.

Both take the same thing in (sound at 16,000 samples a second) and give the
same thing out (the words), so the rest of Producer doesn't care which is used.
"""

from __future__ import annotations

import logging
import os
import warnings
from typing import Any

WHISPER_SIZES = {
    "base.en": "Whisper, fast (150 MB)",
    "small.en": "Whisper, more accurate (500 MB)",
    "medium.en": "Whisper, most accurate of the three, slowest (1.5 GB)",
}
PARAKEET = "parakeet"
PARAKEET_MODEL = "nemo-parakeet-tdt-0.6b-v2"     # English; made by NVIDIA, licence CC-BY-4.0
SPEECH_MODELS = {**WHISPER_SIZES, PARAKEET: "Parakeet, quickest and most accurate (650 MB)"}
SAMPLE_RATE = 16000


def _quiet_downloads() -> None:
    # Quiet two harmless download notices so the Producer window stays readable.
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    warnings.filterwarnings("ignore", module="huggingface_hub")
    logging.getLogger("huggingface_hub").setLevel(logging.ERROR)


class WhisperEngine:
    takes_hints = True

    def __init__(self, size: str, threads: int) -> None:
        _quiet_downloads()
        from faster_whisper import WhisperModel

        self.name = size
        self.model = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=threads)

    def text(self, audio: Any, hints: str = "", careful: bool = True, skip_silence: bool = True) -> str:
        segments, _ = self.model.transcribe(
            audio,
            language="en",
            beam_size=5 if careful else 1,
            condition_on_previous_text=False,
            initial_prompt=hints or None,
            # Cut out the silent stretches first. Without this, a pause to think
            # can make the speech-to-text decide the request has ended.
            vad_filter=skip_silence,
            vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300} if skip_silence else None,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()


class ParakeetEngine:
    takes_hints = False

    def __init__(self, threads: int) -> None:
        _quiet_downloads()
        import onnx_asr
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        options.log_severity_level = 3
        self.name = PARAKEET
        self.model = onnx_asr.load_model(PARAKEET_MODEL, quantization="int8", sess_options=options,
                                         providers=["CPUExecutionProvider"])

    def text(self, audio: Any, hints: str = "", careful: bool = True, skip_silence: bool = True) -> str:
        if len(audio) < SAMPLE_RATE * 0.2:
            return ""
        return str(self.model.recognize(audio, sample_rate=SAMPLE_RATE) or "").strip()


def load(name: str, threads: int) -> WhisperEngine | ParakeetEngine:
    return ParakeetEngine(threads) if name == PARAKEET else WhisperEngine(name, threads)
