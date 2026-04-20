from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from jarvis_local.assistant import run


ERROR_ALREADY_EXISTS = 183
JARVIS_MUTEX_NAME = "Local\\JarvisAssistantSingleInstance"


def _acquire_single_instance_mutex():
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, JARVIS_MUTEX_NAME)
    if not mutex:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(mutex)
        return None
    return mutex


def _launch_orb(orb_script: Path, jarvis_pid: int) -> None:
    subprocess.Popen(
        [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(orb_script),
            "-JarvisPid",
            str(jarvis_pid),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _start_orb_supervisor(orb_script: Path, jarvis_pid: int) -> tuple[threading.Thread, threading.Event]:
    stop_event = threading.Event()

    def supervise() -> None:
        while not stop_event.is_set():
            try:
                _launch_orb(orb_script, jarvis_pid)
            except Exception:
                pass
            stop_event.wait(4.0)

    thread = threading.Thread(target=supervise, name="jarvis-orb-supervisor", daemon=True)
    thread.start()
    return thread, stop_event


if __name__ == "__main__":
    instance_mutex = _acquire_single_instance_mutex()
    if instance_mutex is None:
        sys.exit(0)

    project_root = Path(__file__).resolve().parent
    orb_script = project_root / "ui" / "jarvis_orb.ps1"
    _, orb_stop_event = _start_orb_supervisor(orb_script, os.getpid())

    try:
        run()
    finally:
        orb_stop_event.set()
        time.sleep(0.2)
        ctypes.windll.kernel32.ReleaseMutex(instance_mutex)
        ctypes.windll.kernel32.CloseHandle(instance_mutex)
