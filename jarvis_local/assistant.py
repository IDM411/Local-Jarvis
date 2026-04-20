from __future__ import annotations

import os
import sys
import time
from typing import Callable

from jarvis_local.audio import WakeDetector
from jarvis_local.config import MEMORY_PATH, ORB_HEARTBEAT_PATH, PID_PATH, STATUS_PATH, load_config
from jarvis_local.intents import parse_intents
from jarvis_local.launcher import execute_intent
from jarvis_local.memory import MemoryStore
from jarvis_local.speech import build_command_recognizer
from jarvis_local.status import is_orb_visible, write_status


StatusCallback = Callable[[str, str], None]


def _print_banner(wake_phrase: str) -> None:
    print("Local AI Jarvis")
    print(f'Double clap or say "{wake_phrase}" to wake. Press Ctrl+C to stop.')


def _fallback_input() -> str:
    print("Audio pipeline unavailable. Type your command instead:")
    return input("> ").strip()


def _wait_for_visible_orb(publish: StatusCallback | None = None) -> None:
    warned = False
    while not is_orb_visible(ORB_HEARTBEAT_PATH):
        if publish is not None and not warned:
            publish("warning", "Orb not visible. Commands are locked until the orb is visible.")
        if not warned:
            print("Orb not visible. Commands are locked until the orb is visible.")
            warned = True
        time.sleep(0.4)


def run(status_callback: StatusCallback | None = None) -> None:
    def publish(state: str, message: str) -> None:
        write_status(STATUS_PATH, state, message)
        if status_callback is not None:
            status_callback(state, message)

    try:
        config = load_config()
    except Exception as exc:  # pragma: no cover
        publish("error", f"Config error: {exc}")
        print(f"Config error: {exc}")
        sys.exit(1)

    memory = MemoryStore.load(MEMORY_PATH)
    PID_PATH.parent.mkdir(parents=True, exist_ok=True)
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")
    _print_banner(config.wake_phrase)
    publish("idle", "Jarvis is running")

    wake_detector: WakeDetector | None = None
    listener: Callable[[], str]

    try:
        wake_detector = WakeDetector(
            threshold=config.clap_threshold,
            clap_window_seconds=config.clap_window_seconds,
            cooldown_seconds=config.cooldown_seconds,
            sample_rate=config.sample_rate,
            input_device=config.input_device,
            wake_phrase=config.wake_phrase,
            model_path=config.vosk_model_path,
        )
        recognizer = build_command_recognizer(config)
        listener = lambda: recognizer.listen_once(config.listen_seconds, config.command_silence_seconds)
        print(f"Command recognizer: {recognizer.label}")
    except Exception as exc:
        publish("warning", f"Audio fallback: {exc}")
        print(f"Audio setup fallback: {exc}")
        listener = _fallback_input

    try:
        while True:
            try:
                _wait_for_visible_orb(publish)
                if wake_detector is not None and listener is not _fallback_input:
                    publish("idle", "Waiting for Jarvis or double clap")
                    wake_reason, inline_command = wake_detector.wait_for_wake()
                    if not is_orb_visible(ORB_HEARTBEAT_PATH):
                        publish("warning", "Orb disappeared. Ignoring wake until the orb is visible again.")
                        print("Orb disappeared. Ignoring wake until the orb is visible again.")
                        continue
                    publish("wake", f"Wake detected by {wake_reason}")
                    print(f"Wake detected by {wake_reason}.")
                    if inline_command:
                        print(f"Heard inline command: {inline_command}")
                        spoken_text = inline_command.strip()
                    else:
                        publish("listening", "Listening for your command")
                        print("Listening...")
                        spoken_text = listener().strip()
                else:
                    spoken_text = listener().strip()
                    publish("listening", "Waiting for typed or spoken command")
                if not spoken_text:
                    publish("warning", "I did not catch that")
                    print("I did not catch that.")
                    continue

                if not is_orb_visible(ORB_HEARTBEAT_PATH):
                    publish("warning", "Orb disappeared before action. Command was ignored.")
                    print("Orb disappeared before action. Command was ignored.")
                    continue

                publish("thinking", spoken_text)
                print(f"Heard: {spoken_text}")
                intents = parse_intents(spoken_text, config, memory)
                if not intents:
                    publish("warning", "No matching local action found")
                    print("No matching app, song, or bundle found in your local config.")
                    continue

                actions: list[str] = []
                for intent in intents:
                    if not is_orb_visible(ORB_HEARTBEAT_PATH):
                        publish("warning", "Orb disappeared during action. Remaining commands were blocked.")
                        print("Orb disappeared during action. Remaining commands were blocked.")
                        break
                    actions.extend(execute_intent(intent, config, memory))
                if actions:
                    publish("success", actions[0])
                    print("\n".join(actions))
                else:
                    publish("warning", "No launchable target was configured")
                    print("I understood the request, but no launchable targets were configured.")
            except KeyboardInterrupt:
                publish("offline", "Jarvis stopped")
                print("\nStopping Jarvis.")
                break
            except Exception as exc:  # pragma: no cover
                publish("error", str(exc))
                print(f"Run error: {exc}")
    finally:
        publish("offline", "Jarvis stopped")
        if PID_PATH.exists():
            PID_PATH.unlink(missing_ok=True)
