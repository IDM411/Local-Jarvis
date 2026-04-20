from __future__ import annotations

import json
import queue
from pathlib import Path

import numpy as np

from jarvis_local.config import AssistantConfig, ROOT

try:
    import sounddevice as sd
except ImportError:  # pragma: no cover
    sd = None

try:
    from faster_whisper import WhisperModel
except ImportError:  # pragma: no cover
    WhisperModel = None

try:
    from vosk import KaldiRecognizer, Model
except ImportError:  # pragma: no cover
    KaldiRecognizer = None
    Model = None


class OfflineSpeechRecognizer:
    def __init__(
        self,
        sample_rate: int,
        input_device: int | str | None,
        *,
        backend: str,
        vosk_model_path: str = "",
        whisper_model: str = "small",
        whisper_device: str = "auto",
        whisper_compute_type: str = "int8",
        whisper_language: str = "",
        speech_threshold: float = 0.015,
    ) -> None:
        if sd is None:
            raise RuntimeError("Missing audio dependencies. Run: pip install -r requirements.txt")

        self.sample_rate = sample_rate
        self.input_device = input_device
        self.backend = (backend or "vosk").strip().lower()
        self.speech_threshold = max(0.001, float(speech_threshold))
        self.whisper_language = whisper_language.strip().lower() or None
        self.label = self.backend

        if self.backend == "whisper":
            if WhisperModel is None:
                raise RuntimeError("Missing faster-whisper. Run: pip install -r requirements.txt")
            model_name = whisper_model.strip() or "small"
            device = whisper_device.strip().lower() or "auto"
            compute_type = whisper_compute_type.strip().lower() or "int8"
            download_root = ROOT / "models" / "faster-whisper"
            download_root.mkdir(parents=True, exist_ok=True)
            self.model, resolved_device = self._build_whisper_model(
                model_name=model_name,
                requested_device=device,
                compute_type=compute_type,
                download_root=str(download_root),
            )
            self.label = f"whisper:{model_name}:{resolved_device}"
            return

        if Model is None or KaldiRecognizer is None:
            raise RuntimeError("Missing Vosk dependencies. Run: pip install -r requirements.txt")
        if not vosk_model_path or not Path(vosk_model_path).exists():
            raise FileNotFoundError("Vosk model path is missing or does not exist in assistant_config.json")
        self.model = Model(vosk_model_path)
        self.label = "vosk"

    def listen_once(self, seconds: int, silence_seconds: float = 1.2) -> str:
        if self.backend == "whisper":
            return self._listen_with_whisper(seconds, silence_seconds)
        return self._listen_with_vosk(seconds, silence_seconds)

    def _listen_with_vosk(self, seconds: int, silence_seconds: float) -> str:
        audio_queue: queue.Queue[bytes] = queue.Queue()
        recognizer = KaldiRecognizer(self.model, self.sample_rate)
        transcript_parts: list[str] = []

        def append_segment(text: str) -> None:
            cleaned = " ".join(text.strip().split())
            if not cleaned:
                return
            if transcript_parts and transcript_parts[-1] == cleaned:
                return
            transcript_parts.append(cleaned)

        def callback(indata, frames, time_info, status) -> None:  # noqa: ANN001
            audio_queue.put(bytes(indata))

        with sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=8000,
            device=self.input_device,
            dtype="int16",
            channels=1,
            callback=callback,
        ):
            chunks = max(1, int(seconds * self.sample_rate / 8000))
            silence_chunks = max(1, int(silence_seconds * self.sample_rate / 8000))
            silent_run = 0
            speech_started = False
            last_partial = ""
            for _ in range(chunks):
                data = audio_queue.get()
                if recognizer.AcceptWaveform(data):
                    payload = json.loads(recognizer.Result())
                    final_text = payload.get("text", "").strip()
                    if final_text:
                        append_segment(final_text)
                        speech_started = True
                        silent_run = 0
                else:
                    partial = json.loads(recognizer.PartialResult()).get("partial", "").strip()
                    if partial:
                        speech_started = True
                        silent_run = 0
                        last_partial = partial
                    elif speech_started:
                        silent_run += 1
                        if silent_run >= silence_chunks:
                            break
            payload = json.loads(recognizer.FinalResult())
            final_text = payload.get("text", "").strip()
            if final_text:
                append_segment(final_text)
            elif not transcript_parts and last_partial:
                append_segment(last_partial)

        return " ".join(transcript_parts).strip()

    def _listen_with_whisper(self, seconds: int, silence_seconds: float) -> str:
        audio = self._capture_speech_audio(seconds, silence_seconds)
        if audio.size == 0:
            return ""

        segments, _ = self.model.transcribe(
            audio,
            beam_size=5,
            language=self.whisper_language,
            condition_on_previous_text=False,
            vad_filter=False,
            temperature=0.0,
        )
        parts = [" ".join(segment.text.strip().split()) for segment in segments if segment.text.strip()]
        return " ".join(part for part in parts if part).strip()

    def _capture_speech_audio(self, seconds: int, silence_seconds: float) -> np.ndarray:
        audio_queue: queue.Queue[bytes] = queue.Queue()

        def callback(indata, frames, time_info, status) -> None:  # noqa: ANN001
            audio_queue.put(bytes(indata))

        with sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=8000,
            device=self.input_device,
            dtype="int16",
            channels=1,
            callback=callback,
        ):
            chunks = max(1, int(seconds * self.sample_rate / 8000))
            silence_chunks = max(1, int(silence_seconds * self.sample_rate / 8000))
            speech_started = False
            silent_run = 0
            collected: list[bytes] = []
            pre_roll: list[bytes] = []

            for _ in range(chunks):
                data = audio_queue.get()
                samples = np.frombuffer(data, dtype=np.int16)
                level = float(np.max(np.abs(samples))) / 32768.0 if samples.size else 0.0

                if level >= self.speech_threshold:
                    if not speech_started and pre_roll:
                        collected.extend(pre_roll[-2:])
                    speech_started = True
                    silent_run = 0
                    collected.append(data)
                    continue

                if not speech_started:
                    pre_roll.append(data)
                    if len(pre_roll) > 3:
                        pre_roll.pop(0)
                    continue

                collected.append(data)
                silent_run += 1
                if silent_run >= silence_chunks:
                    break

        if not collected:
            return np.array([], dtype=np.float32)

        audio = np.frombuffer(b"".join(collected), dtype=np.int16).astype(np.float32) / 32768.0
        return audio

    def _build_whisper_model(
        self,
        *,
        model_name: str,
        requested_device: str,
        compute_type: str,
        download_root: str,
    ) -> tuple[WhisperModel, str]:
        attempts: list[tuple[str, str]] = []
        if requested_device:
            attempts.append((requested_device, compute_type))
        if requested_device != "cpu":
            attempts.append(("cpu", "int8"))

        seen: set[tuple[str, str]] = set()
        errors: list[str] = []
        for device, current_compute_type in attempts:
            key = (device, current_compute_type)
            if key in seen:
                continue
            seen.add(key)
            try:
                model = WhisperModel(
                    model_name,
                    device=device,
                    compute_type=current_compute_type,
                    download_root=download_root,
                )
                return model, device
            except Exception as exc:
                errors.append(f"{device}/{current_compute_type}: {exc}")

        raise RuntimeError("; ".join(errors))


def build_command_recognizer(config: AssistantConfig) -> OfflineSpeechRecognizer:
    errors: list[str] = []
    backends = [config.speech_backend]
    if config.speech_backend != "vosk":
        backends.append("vosk")

    for backend in backends:
        try:
            return OfflineSpeechRecognizer(
                sample_rate=config.sample_rate,
                input_device=config.input_device,
                backend=backend,
                vosk_model_path=config.vosk_model_path,
                whisper_model=config.whisper_model,
                whisper_device=config.whisper_device,
                whisper_compute_type=config.whisper_compute_type,
                whisper_language=config.whisper_language,
                speech_threshold=config.command_speech_threshold,
            )
        except Exception as exc:  # pragma: no cover
            errors.append(f"{backend}: {exc}")

    raise RuntimeError("; ".join(errors) if errors else "No speech recognizer could be initialized.")
