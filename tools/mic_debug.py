from __future__ import annotations

import queue
import time

import numpy as np
import sounddevice as sd

from jarvis_local.config import load_config


def main() -> None:
    config = load_config()
    q: queue.Queue[float] = queue.Queue()
    print(f"Using input device: {config.input_device}")
    print(f"Current clap threshold: {config.clap_threshold}")
    print("Clap near the mic. Press Ctrl+C to stop.")

    def callback(indata, frames, time_info, status) -> None:  # noqa: ANN001
        q.put(float(np.max(np.abs(indata))))

    last_print = 0.0
    peak = 0.0
    with sd.InputStream(
        samplerate=config.sample_rate,
        channels=1,
        dtype="float32",
        device=config.input_device,
        callback=callback,
    ):
        while True:
            volume = q.get()
            peak = max(peak, volume)
            now = time.time()
            if now - last_print >= 0.2:
                marker = " < threshold hit" if volume >= config.clap_threshold else ""
                print(f"volume={volume:.3f} peak={peak:.3f}{marker}")
                last_print = now


if __name__ == "__main__":
    main()
