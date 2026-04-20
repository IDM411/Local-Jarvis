from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
CONFIG_PATH = CONFIG_DIR / "assistant_config.json"
EXAMPLE_CONFIG_PATH = CONFIG_DIR / "assistant_config.example.json"
MEMORY_PATH = DATA_DIR / "memory.json"
STATUS_PATH = DATA_DIR / "status.json"
PID_PATH = DATA_DIR / "jarvis.pid"
ORB_HEARTBEAT_PATH = DATA_DIR / "orb_heartbeat.json"
SPOTIFY_AUTH_PATH = DATA_DIR / "spotify_auth.json"


@dataclass(slots=True)
class TargetEntry:
    target: str
    aliases: list[str] = field(default_factory=list)
    spoken_aliases: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AssistantConfig:
    assistant_name: str
    wake_phrase: str
    speech_backend: str
    input_device: int | str | None
    sample_rate: int
    clap_threshold: float
    clap_window_seconds: float
    cooldown_seconds: float
    listen_seconds: int
    command_silence_seconds: float
    command_speech_threshold: float
    whisper_model: str
    whisper_device: str
    whisper_compute_type: str
    whisper_language: str
    open_news_in_browser: bool
    news_headline_count: int
    music_volume_boost: int
    spotify_client_id: str
    spotify_redirect_uri: str
    spotify_market: str
    spotify_device_keywords: list[str]
    spotify_warm_focus_delay_ms: int
    spotify_focus_delay_ms: int
    vosk_model_path: str
    steam_root_paths: list[str]
    app_discovery_paths: list[str]
    game_library_paths: list[str]
    music_library_paths: list[str]
    max_scan_depth: int
    apps: dict[str, TargetEntry]
    games: dict[str, TargetEntry]
    songs: dict[str, TargetEntry]
    websites: dict[str, TargetEntry]
    folders: dict[str, TargetEntry]
    bundles: dict[str, list[str]]


def _coerce_targets(raw_targets: dict[str, Any]) -> dict[str, TargetEntry]:
    result: dict[str, TargetEntry] = {}
    for name, payload in raw_targets.items():
        result[name.lower()] = TargetEntry(
            target=str(payload["target"]),
            aliases=[alias.lower() for alias in payload.get("aliases", [])],
            spoken_aliases=[alias.lower() for alias in payload.get("spoken_aliases", payload.get("pronunciations", []))],
        )
    return result


def _default_folder_targets() -> dict[str, TargetEntry]:
    home = Path.home()
    return {
        "downloads": TargetEntry(target=str(home / "Downloads"), aliases=["download folder"]),
        "documents": TargetEntry(target=str(home / "Documents"), aliases=["document folder", "docs"]),
        "desktop": TargetEntry(target=str(home / "Desktop"), aliases=[]),
        "music": TargetEntry(target=str(home / "Music"), aliases=["songs folder"]),
        "pictures": TargetEntry(target=str(home / "Pictures"), aliases=["photos"]),
    }


def ensure_layout() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _normalize_name(path: Path) -> str:
    return path.stem.replace("_", " ").replace("-", " ").strip().lower()


def _looks_like_helper_executable(path: Path) -> bool:
    helper_tokens = (
        "crash",
        "report",
        "unins",
        "uninstall",
        "setup",
        "installer",
        "install",
        "redist",
        "service",
        "helper",
        "launcherhelper",
        "cleanup",
        "support",
        "updater",
        "eula",
        "activation",
        "dxsetup",
        "vc_redist",
        "easyanticheat",
        "be service",
        "anti cheat",
        "cefsharp",
        "createdump",
    )
    normalized = _normalize_name(path)
    return any(token in normalized for token in helper_tokens)


def _looks_like_unwanted_auto_entry(path: Path, normalized_name: str) -> bool:
    lower_path = str(path).lower()
    blocked_names = {
        "ea",
        "ea app updater",
        "ea updater",
        "ea error reporter",
        "app recovery",
        "firefox private browsing",
        "epic games launcher",
        "game",
        "launcher",
        "cleaner",
        "python",
        "pythonw",
        "unity appdata",
        "unity temp",
    }
    blocked_path_tokens = (
        "\\programs\\ea\\",
        "/programs/ea/",
    )
    if normalized_name in blocked_names:
        return True
    if normalized_name.endswith(" launcher"):
        return True
    if "prelauncher" in normalized_name or "protected game" in normalized_name:
        return True
    return any(token in lower_path for token in blocked_path_tokens)


def _discover_targets(paths: list[str], suffixes: tuple[str, ...], max_scan_depth: int) -> dict[str, TargetEntry]:
    discovered: dict[str, TargetEntry] = {}
    for raw_path in paths:
        expanded = Path(os.path.expandvars(raw_path)).expanduser()
        if not expanded.exists():
            continue

        root_depth = len(expanded.parts)
        for current_root, dirnames, filenames in os.walk(expanded):
            current_path = Path(current_root)
            depth = len(current_path.parts) - root_depth
            if depth >= max_scan_depth:
                dirnames[:] = []

            for filename in filenames:
                candidate = current_path / filename
                if candidate.suffix.lower() not in suffixes:
                    continue
                if candidate.suffix.lower() == ".exe" and _looks_like_helper_executable(candidate):
                    continue
                name = _normalize_name(candidate)
                if _looks_like_unwanted_auto_entry(candidate, name):
                    continue
                discovered.setdefault(name, TargetEntry(target=str(candidate), aliases=[]))
    return discovered


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _discover_steam_games(steam_root_paths: list[str]) -> dict[str, TargetEntry]:
    discovered: dict[str, TargetEntry] = {}
    library_paths: list[Path] = []

    for raw_root in steam_root_paths:
        root = Path(os.path.expandvars(raw_root)).expanduser()
        if not root.exists():
            continue

        steamapps = root / "steamapps"
        if steamapps.exists():
            library_paths.append(root)

        library_vdf = steamapps / "libraryfolders.vdf"
        if not library_vdf.exists():
            continue

        contents = _read_text(library_vdf)
        for match in re.finditer(r'"path"\s+"([^"]+)"', contents):
            library_path = Path(match.group(1).replace("\\\\", "\\"))
            if library_path.exists() and library_path not in library_paths:
                library_paths.append(library_path)

    for library in library_paths:
        steamapps = library / "steamapps"
        if not steamapps.exists():
            continue

        for manifest in steamapps.glob("appmanifest_*.acf"):
            contents = _read_text(manifest)
            appid_match = re.search(r'"appid"\s+"(\d+)"', contents)
            name_match = re.search(r'"name"\s+"([^"]+)"', contents)
            if not appid_match or not name_match:
                continue

            appid = appid_match.group(1)
            display_name = name_match.group(1).strip()
            normalized_name = display_name.lower()
            discovered[normalized_name] = TargetEntry(
                target=f"steam://rungameid/{appid}",
                aliases=[],
            )

            compact_name = re.sub(r"[^a-z0-9 ]+", "", normalized_name).strip()
            if compact_name and compact_name != normalized_name:
                discovered[normalized_name].aliases.append(compact_name)

    return discovered


def load_config() -> AssistantConfig:
    ensure_layout()
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            "Missing config/assistant_config.json. Copy config/assistant_config.example.json "
            "to config/assistant_config.json and edit it for your machine."
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)

    app_discovery_paths = list(
        raw.get(
            "app_discovery_paths",
            [
                r"%APPDATA%\Microsoft\Windows\Start Menu\Programs",
                r"%ProgramData%\Microsoft\Windows\Start Menu\Programs",
            ],
        )
    )
    steam_root_paths = list(
        raw.get(
            "steam_root_paths",
            [
                r"C:\Program Files (x86)\Steam",
                r"C:\Program Files\Steam",
            ],
        )
    )
    game_library_paths = list(
        raw.get(
            "game_library_paths",
            [
                r"C:\XboxGames",
                r"D:\Games",
                r"D:\SteamLibrary\steamapps\common",
            ],
        )
    )
    music_library_paths = list(raw.get("music_library_paths", [str(Path.home() / "Music")]))
    max_scan_depth = int(raw.get("max_scan_depth", 4))

    return AssistantConfig(
        assistant_name=raw.get("assistant_name", "Jarvis"),
        wake_phrase=str(raw.get("wake_phrase", "jarvis")).strip().lower(),
        speech_backend=str(raw.get("speech_backend", "whisper")).strip().lower(),
        input_device=raw.get("input_device"),
        sample_rate=int(raw.get("sample_rate", 16000)),
        clap_threshold=float(raw.get("clap_threshold", 0.55)),
        clap_window_seconds=float(raw.get("clap_window_seconds", 0.8)),
        cooldown_seconds=float(raw.get("cooldown_seconds", 2.0)),
        listen_seconds=int(raw.get("listen_seconds", 8)),
        command_silence_seconds=float(raw.get("command_silence_seconds", 1.2)),
        command_speech_threshold=float(raw.get("command_speech_threshold", 0.015)),
        whisper_model=str(raw.get("whisper_model", "small")).strip(),
        whisper_device=str(raw.get("whisper_device", "auto")).strip().lower(),
        whisper_compute_type=str(raw.get("whisper_compute_type", "int8")).strip().lower(),
        whisper_language=str(raw.get("whisper_language", "")).strip().lower(),
        open_news_in_browser=bool(raw.get("open_news_in_browser", True)),
        news_headline_count=max(1, int(raw.get("news_headline_count", 3))),
        music_volume_boost=int(raw.get("music_volume_boost", 14)),
        spotify_client_id=str(raw.get("spotify_client_id", "")).strip(),
        spotify_redirect_uri=str(raw.get("spotify_redirect_uri", "http://127.0.0.1:43821/callback")).strip(),
        spotify_market=str(raw.get("spotify_market", "US")).strip(),
        spotify_device_keywords=[item.lower() for item in raw.get("spotify_device_keywords", ["spotify", "desktop", "computer"])],
        spotify_warm_focus_delay_ms=int(raw.get("spotify_warm_focus_delay_ms", 700)),
        spotify_focus_delay_ms=int(raw.get("spotify_focus_delay_ms", 2200)),
        vosk_model_path=str(raw.get("vosk_model_path", "")).strip(),
        steam_root_paths=steam_root_paths,
        app_discovery_paths=app_discovery_paths,
        game_library_paths=game_library_paths,
        music_library_paths=music_library_paths,
        max_scan_depth=max_scan_depth,
        apps={
            **_discover_targets(app_discovery_paths, (".lnk", ".exe", ".url"), max_scan_depth),
            **_coerce_targets(raw.get("apps", {})),
        },
        games={
            **_discover_steam_games(steam_root_paths),
            **_discover_targets(game_library_paths, (".lnk", ".exe", ".url"), max_scan_depth),
            **_coerce_targets(raw.get("games", {})),
        },
        songs={
            **_discover_targets(music_library_paths, (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg"), max_scan_depth),
            **_coerce_targets(raw.get("songs", {})),
        },
        websites=_coerce_targets(
            raw.get(
                "websites",
                {
                    "youtube": {"target": "https://www.youtube.com", "aliases": []},
                    "gmail": {"target": "https://mail.google.com", "aliases": ["email"]},
                    "github": {"target": "https://github.com", "aliases": []},
                    "reddit": {"target": "https://www.reddit.com", "aliases": []},
                },
            )
        ),
        folders={**_default_folder_targets(), **_coerce_targets(raw.get("folders", {}))},
        bundles={key.lower(): [item.lower() for item in value] for key, value in raw.get("bundles", {}).items()},
    )
