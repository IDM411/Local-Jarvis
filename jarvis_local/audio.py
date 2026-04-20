from __future__ import annotations

import json
import queue
import time

import numpy as np

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None

try:
    from vosk import KaldiRecognizer, Model
except ImportError:  # pragma: no cover
    KaldiRecognizer = None
    Model = None


class WakeDetector:
    def __init__(
        self,
        threshold: float,
        clap_window_seconds: float,
        cooldown_seconds: float,
        sample_rate: int,
        input_device: int | str | None,
        wake_phrase: str,
        model_path: str,
    ) -> None:
        self.threshold = threshold
        self.clap_window_seconds = clap_window_seconds
        self.cooldown_seconds = cooldown_seconds
        self.sample_rate = sample_rate
        self.input_device = input_device
        self.wake_phrase = wake_phrase.strip().lower()
        self.keyword_recognizer = None
        if self.wake_phrase and Model is not None and KaldiRecognizer is not None and model_path:
            model = Model(model_path)
            grammar = json.dumps([self.wake_phrase, "[unk]"])
            self.keyword_recognizer = KaldiRecognizer(model, self.sample_rate, grammar)

    def _extract_wake_command(self, text: str) -> str | None:
        normalized = text.strip().lower()
        if not normalized or not self.wake_phrase:
            return None
        if normalized == self.wake_phrase:
            return ""
        prefix = f"{self.wake_phrase} "
        if normalized.startswith(prefix):
            return normalized[len(prefix) :].strip()
        return None

    def wait_for_wake(self) -> tuple[str, str]:
        if sd is None:
            raise RuntimeError("sounddevice is not installed. Run: pip install -r requirements.txt")

        q: queue.Queue[bytes] = queue.Queue()
        clap_times: list[float] = []
        last_triggered = 0.0

        def callback(indata, frames, time_info, status) -> None:  # noqa: ANN001
            q.put(bytes(indata))

        with sd.RawInputStream(
            samplerate=self.sample_rate,
            channels=1,
            blocksize=8000,
            dtype="int16",
            device=self.input_device,
            callback=callback,
        ):
            while True:
                data = q.get()
                now = time.time()
                volume = float(np.max(np.abs(np.frombuffer(data, dtype=np.int16)))) / 32768.0
                if volume < self.threshold:
                    pass
                elif now - last_triggered >= self.cooldown_seconds:
                    clap_times = [stamp for stamp in clap_times if now - stamp <= self.clap_window_seconds]
                    clap_times.append(now)
                    if len(clap_times) >= 2:
                        last_triggered = now
                        clap_times.clear()
                        return "clap", ""

                if self.keyword_recognizer is not None:
                    if self.keyword_recognizer.AcceptWaveform(data):
                        result = json.loads(self.keyword_recognizer.Result()).get("text", "").strip().lower()
                        trailing = self._extract_wake_command(result)
                        if trailing is not None:
                            last_triggered = now
                            clap_times.clear()
                            return "voice", trailing
