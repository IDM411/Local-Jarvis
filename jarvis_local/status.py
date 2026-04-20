from __future__ import annotations

import json
from pathlib import Path
import time


def write_status(path: Path, state: str, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump({"state": state, "message": message}, handle)


def write_orb_heartbeat(path: Path, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump({"pid": pid, "visible": True, "timestamp": time.time()}, handle)


def clear_orb_heartbeat(path: Path) -> None:
    path.unlink(missing_ok=True)


def is_orb_visible(path: Path, max_age_seconds: float = 2.5) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not payload.get("visible", False):
        return False
    timestamp = payload.get("timestamp")
    if not isinstance(timestamp, (int, float)):
        return False
    return (time.time() - float(timestamp)) <= max_age_seconds
