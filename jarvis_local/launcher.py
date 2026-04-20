from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import urllib.parse
from pathlib import Path
from typing import Iterable

import requests

from jarvis_local.config import AssistantConfig, TargetEntry
from jarvis_local.intents import Intent
from jarvis_local.memory import MemoryStore
from jarvis_local.news import fetch_news_headlines
from jarvis_local.spotify_api import SpotifyAuthError, play_spotify_uri, play_track_query

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
KEYEVENTF_KEYUP = 0x0002
YOUTUBE_SEARCH_URL = "https://www.youtube.com/results"
YOUTUBE_WATCH_URL = "https://www.youtube.com/watch"
GOOGLE_SEARCH_URL = "https://www.google.com/search"
GOOGLE_NEWS_URL = "https://news.google.com"


def _has_launchable_target(target: str) -> bool:
    normalized = target.strip()
    lower_target = normalized.lower()
    if lower_target.startswith(("shell:", "spotify:", "http://", "https://")):
        return True
    if " --" in normalized:
        executable = normalized.split(" --", 1)[0]
        return Path(executable).exists()
    return Path(normalized).exists()


def _launch_target(raw_target: str) -> None:
    target = raw_target.strip()
    lower_target = target.lower()

    if lower_target.startswith(("http://", "https://", "spotify:", "shell:")):
        os.startfile(target)  # type: ignore[attr-defined]
        return

    if " --" in target and Path(target.split(" --", 1)[0]).exists():
        executable, arguments = target.split(" --", 1)
        subprocess.Popen([executable, *arguments.split()], shell=False)
        return

    path = Path(target)
    if path.exists():
        os.startfile(str(path))  # type: ignore[attr-defined]
        return

    os.startfile(target)  # type: ignore[attr-defined]


def _normalize_lookup_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _iter_start_menu_shortcuts() -> Iterable[Path]:
    roots = [
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs")),
    ]
    seen: set[Path] = set()
    for root in roots:
        if not root.exists() or root in seen:
            continue
        seen.add(root)
        for suffix in ("*.lnk", "*.url", "*.exe"):
            yield from root.rglob(suffix)


def _find_fallback_target(entry_name: str, entry: TargetEntry) -> str | None:
    patterns = {entry_name.lower(), *[alias.lower() for alias in entry.aliases], *[alias.lower() for alias in entry.spoken_aliases]}
    best_target: str | None = None
    best_score = 0.0

    for candidate in _iter_start_menu_shortcuts():
        score = _close_match_score(patterns, _normalize_lookup_text(candidate.stem))
        if score > best_score:
            best_score = score
            best_target = str(candidate)

    if best_target and best_score >= 0.8:
        return best_target

    normalized_name = _normalize_lookup_text(entry_name)
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    executable_hints = {
        "spotify": [local_app_data / "Microsoft" / "WindowsApps" / "Spotify.exe", Path(r"C:\Users\ivann\AppData\Roaming\Spotify\Spotify.exe")],
        "discord": [local_app_data / "Discord" / "Update.exe"],
    }
    for candidate in executable_hints.get(normalized_name, []):
        if candidate.exists():
            if normalized_name == "discord":
                return f"{candidate} --processStart Discord.exe"
            return str(candidate)

    if normalized_name == "spotify":
        return "spotify:"
    return None


def _open_entry(entry: TargetEntry, entry_name: str = "") -> None:
    candidates = [entry.target]
    if entry_name:
        fallback = _find_fallback_target(entry_name, entry)
        if fallback and fallback not in candidates:
            candidates.append(fallback)

    last_error: Exception | None = None
    for candidate in candidates:
        try:
            _launch_target(candidate)
            return
        except Exception as exc:
            last_error = exc

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"No launch target available for {entry_name or entry.target}")


def _has_installed_app(config: AssistantConfig, app_name: str) -> bool:
    entry = config.apps.get(app_name.lower())
    if entry is None:
        return False
    return _has_launchable_target(entry.target)


def _is_process_running(image_name: str) -> bool:
    try:
        output = subprocess.check_output(
            ["tasklist", "/fi", f"imagename eq {image_name}", "/fo", "csv", "/nh"],
            text=True,
            encoding="utf-8",
            errors="ignore",
        ).strip()
    except Exception:
        return False
    return bool(output) and "no tasks are running" not in output.lower()


def _spotify_play_search_result(query: str, focus_delay_ms: int) -> None:
    if not _is_process_running("Spotify.exe"):
        _launch_target("spotify:")
    escaped_query = query.replace("'", "''")
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"Set-Clipboard -Value '{escaped_query}'; "
        f"Start-Sleep -Milliseconds {max(1200, focus_delay_ms)}; "
        "$activated = $ws.AppActivate('Spotify'); "
        "if (-not $activated) { "
        "Start-Process 'spotify:'; "
        "Start-Sleep -Milliseconds 1800; "
        "$activated = $ws.AppActivate('Spotify'); "
        "} "
        "if (-not $activated) { exit 1 }; "
        "Start-Sleep -Milliseconds 450; "
        "$ws.SendKeys('^l'); "
        "Start-Sleep -Milliseconds 220; "
        "$ws.SendKeys('^a'); "
        "Start-Sleep -Milliseconds 140; "
        "$ws.SendKeys('^v'); "
        "Start-Sleep -Milliseconds 650; "
        "$ws.SendKeys('{TAB}'); "
        "Start-Sleep -Milliseconds 240; "
        "$ws.SendKeys('{ENTER}'); "
        "Start-Sleep -Milliseconds 500; "
        "$activated = $ws.AppActivate('Spotify'); "
        "if (-not $activated) { exit 1 }"
    )
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("Spotify automation could not focus the app window.")


def _boost_music_volume(config: AssistantConfig) -> int:
    amount = max(0, int(config.music_volume_boost))
    if amount:
        _apply_volume_delta(amount, "up")
    return amount


def _resolve_youtube_watch_url(query: str) -> str | None:
    try:
        response = requests.get(
            YOUTUBE_SEARCH_URL,
            params={"search_query": query},
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=10,
        )
        response.raise_for_status()
    except Exception:
        return None

    video_ids: list[str] = []
    for video_id in re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', response.text):
        if video_id not in video_ids:
            video_ids.append(video_id)

    if not video_ids:
        return None

    return f"{YOUTUBE_WATCH_URL}?v={video_ids[0]}&autoplay=1"


def _resolve_google_top_result_url(query: str) -> str | None:
    try:
        response = requests.get(
            GOOGLE_SEARCH_URL,
            params={"q": query},
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=10,
        )
        response.raise_for_status()
    except Exception:
        return None

    for match in re.finditer(r'href="/url\?q=(https?[^"&]+)', response.text):
        try:
            url = urllib.parse.unquote(match.group(1))
        except Exception:
            continue
        if "google." in urllib.parse.urlparse(url).netloc:
            continue
        return url
    return None


def _build_google_news_url(query: str) -> str:
    cleaned = query.strip()
    if not cleaned or cleaned == "world":
        return "https://news.google.com/topstories?hl=en-US&gl=US&ceid=US:en"
    return f"{GOOGLE_NEWS_URL}/search?q={urllib.parse.quote(cleaned)}&hl=en-US&gl=US&ceid=US:en"


def _normalize_close_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _close_match_score(patterns: set[str], haystack: str) -> float:
    normalized_haystack = _normalize_close_text(haystack)
    if not normalized_haystack:
        return 0.0

    haystack_tokens = set(normalized_haystack.split())
    compact_haystack = normalized_haystack.replace(" ", "")
    best = 0.0
    for pattern in patterns:
        normalized_pattern = _normalize_close_text(pattern)
        if not normalized_pattern:
            continue

        compact_pattern = normalized_pattern.replace(" ", "")
        if normalized_pattern in normalized_haystack or compact_pattern in compact_haystack:
            best = max(best, 1.0)

        tokens = [token for token in normalized_pattern.split() if len(token) > 2]
        if not tokens:
            continue
        overlap = len(set(tokens) & haystack_tokens)
        ratio = overlap / len(set(tokens))
        if overlap >= 2:
            best = max(best, 0.75 + ratio * 0.2)
        elif len(tokens) == 1 and overlap == 1:
            best = max(best, 0.8)
    return best


def _enumerate_processes() -> list[dict[str, object]]:
    script = (
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,Name,ExecutablePath,CommandLine | "
        "ConvertTo-Json -Compress"
    )
    try:
        output = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", script],
            text=True,
            encoding="utf-8",
            errors="ignore",
        ).strip()
    except Exception:
        return []

    if not output:
        return []

    try:
        payload = json.loads(output)
    except Exception:
        return []

    if isinstance(payload, dict):
        payload = [payload]
    return [item for item in payload if isinstance(item, dict)]


def _close_app(name: str, entry: TargetEntry | None = None) -> bool:
    patterns = {
        name.lower(),
        name.lower().replace(" ", ""),
        name.lower().replace(" ", "-"),
        name.lower().replace(" ", "_"),
    }
    if entry is not None:
        patterns.update(alias.lower() for alias in entry.aliases)
        patterns.update(alias.lower() for alias in entry.spoken_aliases)

    processes = _enumerate_processes()
    killed = False
    for process in processes:
        process_id = process.get("ProcessId")
        if not process_id:
            continue
        haystack = " ".join(
            str(process.get(field, "") or "")
            for field in ("Name", "ExecutablePath", "CommandLine")
        )
        if _close_match_score(patterns, haystack) >= 0.95:
            subprocess.run(["taskkill", "/pid", str(process_id), "/t", "/f"], capture_output=True, text=True)
            killed = True
    return killed


def _press_volume_key(vk_code: int, presses: int = 1) -> None:
    user32 = ctypes.windll.user32
    for _ in range(max(1, presses)):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, KEYEVENTF_KEYUP, 0)


def _apply_volume_delta(amount: int, direction: str) -> None:
    presses = max(1, round(abs(amount) / 2))
    if direction == "up":
        _press_volume_key(VK_VOLUME_UP, presses)
    else:
        _press_volume_key(VK_VOLUME_DOWN, presses)


def execute_intent(intent: Intent, config: AssistantConfig, memory: MemoryStore) -> list[str]:
    actions: list[str] = []

    if intent.action == "media_pause":
        _press_volume_key(VK_MEDIA_PLAY_PAUSE, 1)
        actions.append("paused playback")
        return actions

    if intent.action == "media_resume":
        _press_volume_key(VK_MEDIA_PLAY_PAUSE, 1)
        actions.append("resumed playback")
        return actions

    if intent.action == "media_next":
        _press_volume_key(VK_MEDIA_NEXT_TRACK, 1)
        actions.append("skipped to the next track")
        return actions

    if intent.action == "media_previous":
        _press_volume_key(VK_MEDIA_PREV_TRACK, 1)
        actions.append("went back to the previous track")
        return actions

    if intent.action == "volume_up":
        _apply_volume_delta(intent.amount or 10, "up")
        actions.append(f"turned volume up by about {intent.amount or 10}%")
        return actions

    if intent.action == "volume_down":
        _apply_volume_delta(intent.amount or 10, "down")
        actions.append(f"turned volume down by about {intent.amount or 10}%")
        return actions

    if intent.action == "volume_mute":
        _press_volume_key(VK_VOLUME_MUTE, 1)
        actions.append("toggled mute")
        return actions

    if intent.action == "volume_unmute":
        _press_volume_key(VK_VOLUME_MUTE, 1)
        actions.append("toggled sound back on")
        return actions

    if intent.action == "web_search" and intent.query:
        if intent.open_direct:
            top_result = _resolve_google_top_result_url(intent.query)
            if top_result:
                _launch_target(top_result)
                actions.append(f"opened top web result for: {intent.query}")
                return actions
        _launch_target(f"{GOOGLE_SEARCH_URL}?q={urllib.parse.quote_plus(intent.query)}")
        actions.append(f"searched the web for: {intent.query}")
        return actions

    if intent.action == "news_search":
        headlines = []
        try:
            headlines = fetch_news_headlines(intent.query, config.news_headline_count)
        except Exception:
            headlines = []

        if config.open_news_in_browser:
            _launch_target(_build_google_news_url(intent.query))

        topic = intent.query if intent.query and intent.query != "world" else "world"
        if headlines:
            browser_suffix = " and opened Google News" if config.open_news_in_browser else ""
            headline_count = len(headlines)
            actions.append(f"fetched {headline_count} latest headlines for {topic}{browser_suffix}")
        elif config.open_news_in_browser:
            if intent.query and intent.query != "world":
                actions.append(f"opened latest news for: {intent.query}")
            else:
                actions.append("opened latest world news")
        else:
            actions.append("couldn't fetch headlines right now")
        return actions

    if intent.action == "music_search" and intent.query:
        if intent.music_service == "spotify":
            if _has_installed_app(config, "spotify"):
                if not config.spotify_client_id:
                    raise SpotifyAuthError(
                        "Spotify API setup is incomplete. Add spotify_client_id to config/assistant_config.json "
                        "and add the same redirect URI to your Spotify developer app."
                    )
                chosen_label = play_track_query(config, intent.query)
                boosted = _boost_music_volume(config)
                actions.append(
                    f"started Spotify result: {chosen_label}"
                    + (f" and bumped volume by about {boosted}%" if boosted else "")
                )
            else:
                _launch_target(f"https://open.spotify.com/search/{urllib.parse.quote(intent.query)}")
                actions.append(f"searched Spotify web for: {intent.query}")
        else:
            watch_url = _resolve_youtube_watch_url(intent.query)
            if watch_url:
                _launch_target(watch_url)
                action_label = f"opened YouTube top result for: {intent.query}"
            else:
                _launch_target(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(intent.query)}")
                action_label = f"searched YouTube for: {intent.query}"
            boosted = _boost_music_volume(config)
            actions.append(
                action_label + (f" and bumped volume by about {boosted}%" if boosted else "")
            )
        return actions

    for bundle_name, original in intent.bundles:
        for app_name in config.bundles.get(bundle_name, []):
            entry = config.apps.get(app_name)
            if not entry:
                continue
            try:
                _open_entry(entry, app_name)
                actions.append(f"opened app bundle item: {app_name}")
                memory.reinforce("apps", app_name, app_name)
            except Exception as exc:
                actions.append(f"failed to open app bundle item: {app_name} ({exc})")
        memory.reinforce("bundles", bundle_name, original)

    for app_name, original in intent.apps:
        if intent.action == "close_targets":
            if _close_app(app_name):
                actions.append(f"closed app: {app_name}")
                memory.reinforce("apps", app_name, original)
            continue

        entry = config.apps.get(app_name)
        if not entry:
            continue
        try:
            _open_entry(entry, app_name)
            actions.append(f"opened app: {app_name}")
            memory.reinforce("apps", app_name, original)
        except Exception as exc:
            actions.append(f"failed to open app: {app_name} ({exc})")

    for game_name, original in intent.games:
        entry = config.games.get(game_name)
        if intent.action == "close_targets":
            if _close_app(game_name, entry):
                actions.append(f"closed game: {game_name}")
                memory.reinforce("games", game_name, original)
            continue

        if not entry:
            continue
        try:
            _open_entry(entry, game_name)
            actions.append(f"opened game: {game_name}")
            memory.reinforce("games", game_name, original)
        except Exception as exc:
            actions.append(f"failed to open game: {game_name} ({exc})")

    for folder_name, original in intent.folders:
        entry = config.folders.get(folder_name)
        if not entry:
            continue
        try:
            _open_entry(entry, folder_name)
            actions.append(f"opened folder: {folder_name}")
            memory.reinforce("folders", folder_name, original)
        except Exception as exc:
            actions.append(f"failed to open folder: {folder_name} ({exc})")

    for website_name, original in intent.websites:
        entry = config.websites.get(website_name)
        if not entry:
            continue
        try:
            _open_entry(entry, website_name)
            actions.append(f"opened website: {website_name}")
            memory.reinforce("websites", website_name, original)
        except Exception as exc:
            actions.append(f"failed to open website: {website_name} ({exc})")

    for song_name, original in intent.songs:
        entry = config.songs.get(song_name)
        if not entry:
            continue
        target = entry.target.strip()
        lower_target = target.lower()
        try:
            if lower_target.startswith("spotify:") and _has_installed_app(config, "spotify") and config.spotify_client_id:
                mode = "context" if lower_target.startswith(("spotify:album:", "spotify:playlist:", "spotify:artist:")) else "track"
                play_spotify_uri(config, target, mode=mode, label=song_name)
            else:
                _open_entry(entry, song_name)
            boosted = _boost_music_volume(config)
            actions.append(f"played song: {song_name}" + (f" and bumped volume by about {boosted}%" if boosted else ""))
            memory.reinforce("songs", song_name, original)
        except Exception as exc:
            actions.append(f"failed to play song: {song_name} ({exc})")

    return actions



