from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.parse
import unicodedata
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from difflib import SequenceMatcher

import requests

from jarvis_local.config import SPOTIFY_AUTH_PATH, AssistantConfig


AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_BASE = "https://api.spotify.com/v1"
SCOPES = "user-modify-playback-state user-read-playback-state"


class SpotifyAuthError(RuntimeError):
    """Raised when Spotify auth or playback fails."""


@dataclass(slots=True)
class SpotifyTokenBundle:
    access_token: str
    refresh_token: str
    expires_at: float
    scope: str = ""


@dataclass(slots=True)
class SpotifyPlayTarget:
    uri: str
    mode: str
    label: str


@dataclass(slots=True)
class ParsedMusicQuery:
    raw: str
    title: str
    artist: str = ""
    context: str = ""


@dataclass(slots=True)
class QueryFeatures:
    parsed: ParsedMusicQuery
    normalized_query: str
    query_tokens: set[str]
    phonetic_query: str
    variant_hints: set[str]
    soundtrack_like: bool


VARIANT_HINTS: dict[str, float] = {
    "cover": 10.0,
    "karaoke": 12.0,
    "tribute": 10.0,
    "instrumental": 5.0,
    "piano": 5.0,
    "acoustic": 4.0,
    "live": 4.0,
    "remix": 5.0,
    "sped up": 6.0,
    "speed up": 6.0,
    "slowed": 6.0,
    "nightcore": 7.0,
    "8d": 7.0,
    "reverb": 4.0,
    "demo": 5.0,
}

OFFICIAL_BOOST_HINTS: dict[str, float] = {
    "original soundtrack": 4.0,
    "official soundtrack": 4.0,
    "motion picture soundtrack": 3.0,
    "score": 2.5,
}


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _load_token_bundle(path: Path) -> SpotifyTokenBundle | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return SpotifyTokenBundle(
            access_token=raw["access_token"],
            refresh_token=raw["refresh_token"],
            expires_at=float(raw["expires_at"]),
            scope=raw.get("scope", ""),
        )
    except Exception:
        return None


def _save_token_bundle(path: Path, bundle: SpotifyTokenBundle) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "access_token": bundle.access_token,
        "refresh_token": bundle.refresh_token,
        "expires_at": bundle.expires_at,
        "scope": bundle.scope,
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _api_headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "User-Agent": "LocalAIJarvis/1.0",
    }


class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    server_version = "JarvisSpotifyOAuth/1.0"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        self.server.spotify_params = {key: value[0] for key, value in params.items()}  # type: ignore[attr-defined]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            b"<html><body style='font-family:Segoe UI;padding:24px;background:#120a1e;color:#f3ebff;'>"
            b"<h2>Jarvis Spotify Setup Complete</h2><p>You can close this window and go back to Jarvis.</p>"
            b"</body></html>"
        )

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return


def _listen_for_callback(redirect_uri: str, timeout_seconds: int = 180) -> dict[str, str]:
    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    path = parsed.path or "/callback"
    if not port:
        raise SpotifyAuthError("Spotify redirect URI must include a localhost port.")

    server = HTTPServer((host, port), _OAuthCallbackHandler)
    server.timeout = 0.5
    server.spotify_params = {}  # type: ignore[attr-defined]

    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        server.handle_request()
        params = server.spotify_params  # type: ignore[attr-defined]
        if params:
            actual_path = urllib.parse.urlparse(params.get("_path", path)).path if "_path" in params else path
            if actual_path == path:
                server.server_close()
                return params
    server.server_close()
    raise SpotifyAuthError("Timed out waiting for Spotify authorization.")


def _perform_pkce_auth(config: AssistantConfig) -> SpotifyTokenBundle:
    if not config.spotify_client_id or not config.spotify_redirect_uri:
        raise SpotifyAuthError("Missing Spotify client setup. Add spotify_client_id and spotify_redirect_uri to config.")

    verifier = _b64url(os.urandom(64))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = secrets.token_urlsafe(24)

    auth_url = (
        f"{AUTHORIZE_URL}?client_id={urllib.parse.quote(config.spotify_client_id)}"
        f"&response_type=code"
        f"&redirect_uri={urllib.parse.quote(config.spotify_redirect_uri, safe='')}"
        f"&scope={urllib.parse.quote(SCOPES)}"
        f"&code_challenge_method=S256"
        f"&code_challenge={urllib.parse.quote(challenge)}"
        f"&state={urllib.parse.quote(state)}"
    )

    webbrowser.open(auth_url)
    params = _listen_for_callback(config.spotify_redirect_uri)

    if params.get("state") != state:
        raise SpotifyAuthError("Spotify auth state mismatch.")
    if "error" in params:
        raise SpotifyAuthError(f"Spotify authorization failed: {params['error']}")
    code = params.get("code")
    if not code:
        raise SpotifyAuthError("Spotify authorization did not return a code.")

    response = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        data={
            "client_id": config.spotify_client_id,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.spotify_redirect_uri,
            "code_verifier": verifier,
        },
        timeout=30,
    )
    if response.status_code != 200:
        raise SpotifyAuthError(f"Spotify token exchange failed: {response.text}")

    payload = response.json()
    return SpotifyTokenBundle(
        access_token=payload["access_token"],
        refresh_token=payload["refresh_token"],
        expires_at=time.time() + int(payload.get("expires_in", 3600)) - 60,
        scope=payload.get("scope", ""),
    )


def _refresh_access_token(config: AssistantConfig, refresh_token: str) -> SpotifyTokenBundle:
    response = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        data={
            "client_id": config.spotify_client_id,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    if response.status_code != 200:
        raise SpotifyAuthError(f"Spotify token refresh failed: {response.text}")

    payload = response.json()
    return SpotifyTokenBundle(
        access_token=payload["access_token"],
        refresh_token=payload.get("refresh_token", refresh_token),
        expires_at=time.time() + int(payload.get("expires_in", 3600)) - 60,
        scope=payload.get("scope", ""),
    )


def get_valid_token(config: AssistantConfig) -> SpotifyTokenBundle:
    bundle = _load_token_bundle(SPOTIFY_AUTH_PATH)
    if bundle and bundle.expires_at > time.time():
        return bundle

    if bundle and bundle.refresh_token and config.spotify_client_id:
        refreshed = _refresh_access_token(config, bundle.refresh_token)
        _save_token_bundle(SPOTIFY_AUTH_PATH, refreshed)
        return refreshed

    fresh = _perform_pkce_auth(config)
    _save_token_bundle(SPOTIFY_AUTH_PATH, fresh)
    return fresh


def _get_json(access_token: str, path: str, params: dict[str, str] | None = None) -> dict:
    response = requests.get(
        f"{API_BASE}{path}",
        headers=_api_headers(access_token),
        params=params,
        timeout=30,
    )
    if response.status_code not in (200, 204):
        raise SpotifyAuthError(f"Spotify API request failed: {response.text}")
    if response.status_code == 204:
        return {}
    return response.json()


def _put_json(access_token: str, path: str, payload: dict, params: dict[str, str] | None = None) -> None:
    response = requests.put(
        f"{API_BASE}{path}",
        headers={**_api_headers(access_token), "Content-Type": "application/json"},
        params=params,
        json=payload,
        timeout=30,
    )
    if response.status_code not in (200, 202, 204):
        raise SpotifyAuthError(f"Spotify playback request failed: {response.text}")


def _normalize_text(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    simplified = "".join(char.lower() if char.isalnum() or char.isspace() else " " for char in folded)
    return " ".join(simplified.split())


def _tokenize(text: str) -> set[str]:
    return {token for token in _normalize_text(text).split() if token}


def _parse_music_query(query: str) -> ParsedMusicQuery:
    cleaned = " ".join(query.split()).strip()
    lowered = cleaned.lower()
    separators = (" by ", " from ", " - ")
    for separator in separators:
        if separator in lowered:
            index = lowered.rfind(separator)
            title = cleaned[:index].strip(" -")
            tail = cleaned[index + len(separator) :].strip(" -")
            if not title or not tail:
                continue
            if separator == " by ":
                return ParsedMusicQuery(raw=cleaned, title=title, artist=tail)
            if separator == " from ":
                lowered_tail = _normalize_text(tail)
                context_tokens = {
                    "ost",
                    "soundtrack",
                    "score",
                    "theme",
                    "edition",
                    "expedition",
                    "episode",
                    "movie",
                    "film",
                    "game",
                    "anime",
                    "season",
                }
                if any(token in lowered_tail.split() for token in context_tokens) or any(char.isdigit() for char in tail):
                    return ParsedMusicQuery(raw=cleaned, title=title, context=tail)
                return ParsedMusicQuery(raw=cleaned, title=title, artist=tail)
            return ParsedMusicQuery(raw=cleaned, title=title, artist=tail)
    return ParsedMusicQuery(raw=cleaned, title=cleaned, artist="", context="")


def _build_query_features(query: str) -> QueryFeatures:
    normalized_query = _normalize_text(query)
    return QueryFeatures(
        parsed=_parse_music_query(query),
        normalized_query=normalized_query,
        query_tokens={token for token in normalized_query.split() if token},
        phonetic_query=_phonetic_key(query),
        variant_hints={hint for hint in VARIANT_HINTS if hint in normalized_query},
        soundtrack_like=_soundtrack_like(query),
    )


def _variant_penalty(features: QueryFeatures, title: str, artists: str, album: str) -> float:
    combined = _normalize_text(f"{title} {artists} {album}")
    penalty = 0.0

    for hint, weight in VARIANT_HINTS.items():
        if hint in features.variant_hints:
            continue
        if hint in combined:
            penalty += weight

    if "original" not in features.normalized_query:
        for hint, boost in OFFICIAL_BOOST_HINTS.items():
            if hint in combined:
                penalty -= boost

    return penalty


def _phonetic_key(text: str) -> str:
    normalized = _normalize_text(text)
    if not normalized:
        return ""

    collapsed = normalized
    replacements = (
        ("ph", "f"),
        ("qu", "k"),
        ("ck", "k"),
        ("ll", "y"),
        ("ch", "x"),
        ("sh", "x"),
        ("zh", "j"),
        ("ce", "se"),
        ("ci", "si"),
        ("ge", "je"),
        ("gi", "ji"),
        ("v", "b"),
        ("z", "s"),
        ("x", "s"),
    )
    for source, target in replacements:
        collapsed = collapsed.replace(source, target)

    phonetic_tokens: list[str] = []
    for token in collapsed.split():
        if not token:
            continue
        token = token.replace("y", "i")
        if len(token) > 2:
            token = token[0] + "".join(char for char in token[1:] if char not in "aeiou")
        if token.endswith("ay"):
            token = token[:-2] + "e"
        elif token.endswith("ah"):
            token = token[:-2] + "a"
        elif token.endswith("oh"):
            token = token[:-2] + "o"
        elif token.endswith("eh"):
            token = token[:-2] + "e"
        phonetic_tokens.append(token)
    return " ".join(phonetic_tokens)


def _build_phonetic_variants(query: str) -> list[str]:
    variants: list[str] = []

    def add_variant(value: str) -> None:
        cleaned = " ".join(value.split()).strip()
        if cleaned and cleaned not in variants:
            variants.append(cleaned)

    normalized = _normalize_text(query)
    add_variant(normalized)
    add_variant(_phonetic_key(query))

    if normalized:
        transformed_tokens: list[str] = []
        for token in normalized.split():
            updated = token
            if updated.endswith("ay"):
                updated = updated[:-2] + "e"
            elif updated.endswith("eh"):
                updated = updated[:-2] + "e"
            elif updated.endswith("oh"):
                updated = updated[:-2] + "o"
            elif updated.endswith("ah"):
                updated = updated[:-2] + "a"
            transformed_tokens.append(updated)
        add_variant(" ".join(transformed_tokens))

    return variants[:3]


def _build_query_variants(query: str) -> list[str]:
    parsed = _parse_music_query(query)
    variants: list[str] = []

    def add_variant(value: str) -> None:
        cleaned = " ".join(value.split()).strip()
        if cleaned and cleaned not in variants:
            variants.append(cleaned)

    add_variant(query)
    add_variant(_normalize_text(query))
    if parsed.artist:
        add_variant(f"track:{parsed.title} artist:{parsed.artist}")
        add_variant(f"{parsed.title} {parsed.artist}")
        add_variant(f"{parsed.title} by {parsed.artist}")
    if parsed.context:
        add_variant(f"track:{parsed.title} album:{parsed.context}")
        add_variant(f"{parsed.title} {parsed.context}")
        add_variant(f"{parsed.title} from {parsed.context}")
    add_variant(query.replace(" ost ", " original soundtrack "))
    add_variant(query.replace("OST", "Original Soundtrack"))
    add_variant(query.replace(" soundtrack ", " original soundtrack "))
    add_variant(query.replace(" bgm ", " background music "))

    normalized = query.lower()
    if any(keyword in normalized for keyword in ("ost", "soundtrack", "score", "bgm", "opening", "ending", "theme")):
        add_variant(f"{query} original soundtrack")
        add_variant(f"{query} game soundtrack")
        add_variant(f"{query} movie soundtrack")

    if "(" in query and ")" in query:
        without_parens = []
        depth = 0
        for char in query:
            if char == "(":
                depth += 1
            elif char == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                without_parens.append(char)
        add_variant("".join(without_parens))

    for variant in _build_phonetic_variants(query):
        add_variant(variant)

    return variants[:9]


def _soundtrack_like(query: str) -> bool:
    lowered = query.lower()
    keywords = ("ost", "soundtrack", "score", "bgm", "original soundtrack", "game", "movie", "film", "anime", "opening", "ending", "theme")
    return any(keyword in lowered for keyword in keywords)


def _score_track_result(features: QueryFeatures, item: dict) -> float:
    parsed = features.parsed
    title = item.get("name", "")
    artists = " ".join(artist.get("name", "") for artist in item.get("artists", []))
    album = item.get("album", {}).get("name", "")
    combined_tokens = _tokenize(f"{title} {artists} {album}")
    if not combined_tokens:
        return 0.0

    overlap = len(features.query_tokens & combined_tokens)
    score = overlap * 4
    combined_text = _normalize_text(f"{title} {artists} {album}")
    if features.normalized_query and features.normalized_query in combined_text:
        score += 8
    if parsed.title:
        title_ratio = SequenceMatcher(None, _normalize_text(parsed.title), _normalize_text(title)).ratio()
        score += title_ratio * 4
    if parsed.artist:
        normalized_artist = _normalize_text(parsed.artist)
        item_artist_text = _normalize_text(artists)
        if normalized_artist and normalized_artist in item_artist_text:
            score += 8
        score += SequenceMatcher(None, normalized_artist, item_artist_text).ratio() * 4
    if parsed.context:
        normalized_context = _normalize_text(parsed.context)
        normalized_album = _normalize_text(album)
        if normalized_context and normalized_context in normalized_album:
            score += 8
        score += SequenceMatcher(None, normalized_context, normalized_album).ratio() * 3
    score += SequenceMatcher(None, features.normalized_query, combined_text).ratio() * 3
    phonetic_combined = _phonetic_key(f"{title} {artists} {album}")
    if features.phonetic_query and phonetic_combined:
        if features.phonetic_query in phonetic_combined or phonetic_combined in features.phonetic_query:
            score += 4
        score += SequenceMatcher(None, features.phonetic_query, phonetic_combined).ratio() * 3
    if features.soundtrack_like:
        soundtrack_tokens = {"soundtrack", "score", "ost", "theme", "bgm", "original"}
        score += len(soundtrack_tokens & combined_tokens) * 2
    popularity = int(item.get("popularity", 0))
    score += min(popularity / 25.0, 4.0)
    score -= _variant_penalty(features, title, artists, album)
    return score


def _score_album_result(features: QueryFeatures, item: dict) -> float:
    parsed = features.parsed
    title = item.get("name", "")
    artists = " ".join(artist.get("name", "") for artist in item.get("artists", []))
    album_name = item.get("name", "")
    combined_tokens = _tokenize(f"{title} {artists}")
    if not combined_tokens:
        return 0.0

    overlap = len(features.query_tokens & combined_tokens)
    score = overlap * 4
    combined_text = _normalize_text(f"{title} {artists}")
    if features.normalized_query and features.normalized_query in combined_text:
        score += 10
    if parsed.title:
        title_ratio = SequenceMatcher(None, _normalize_text(parsed.title), _normalize_text(title)).ratio()
        score += title_ratio * 4
    if parsed.artist:
        normalized_artist = _normalize_text(parsed.artist)
        item_artist_text = _normalize_text(artists)
        if normalized_artist and normalized_artist in item_artist_text:
            score += 8
        score += SequenceMatcher(None, normalized_artist, item_artist_text).ratio() * 4
    if parsed.context:
        normalized_context = _normalize_text(parsed.context)
        normalized_album = _normalize_text(album_name)
        if normalized_context and normalized_context in normalized_album:
            score += 8
        score += SequenceMatcher(None, normalized_context, normalized_album).ratio() * 3
    score += SequenceMatcher(None, features.normalized_query, combined_text).ratio() * 3
    phonetic_combined = _phonetic_key(f"{title} {artists}")
    if features.phonetic_query and phonetic_combined:
        if features.phonetic_query in phonetic_combined or phonetic_combined in features.phonetic_query:
            score += 4
        score += SequenceMatcher(None, features.phonetic_query, phonetic_combined).ratio() * 3
    soundtrack_tokens = {"soundtrack", "score", "ost", "theme", "bgm", "original"}
    score += len(soundtrack_tokens & combined_tokens) * 3
    if item.get("album_type") == "album":
        score += 2
    score -= _variant_penalty(features, title, artists, album_name)
    return score


def search_play_target(config: AssistantConfig, query: str) -> SpotifyPlayTarget:
    bundle = get_valid_token(config)
    features = _build_query_features(query)
    best_track: tuple[float, dict] | None = None
    best_album: tuple[float, dict] | None = None
    search_types = "track,album" if (features.soundtrack_like or features.parsed.context) else "track"

    for variant in _build_query_variants(query):
        params = {
            "q": variant,
            "type": search_types,
            "limit": "8",
        }
        if config.spotify_market:
            params["market"] = config.spotify_market
        result = _get_json(bundle.access_token, "/search", params=params)

        for item in result.get("tracks", {}).get("items", []):
            score = _score_track_result(features, item)
            if best_track is None or score > best_track[0]:
                best_track = (score, item)

        for item in result.get("albums", {}).get("items", []):
            score = _score_album_result(features, item)
            if best_album is None or score > best_album[0]:
                best_album = (score, item)

    if best_track is None and best_album is None:
        raise SpotifyAuthError(f"No Spotify result found for '{query}'.")

    prefer_album = features.soundtrack_like and best_album is not None and (
        best_track is None or best_album[0] >= best_track[0] - 1
    )

    if prefer_album:
        album = best_album[1]
        artists = ", ".join(artist.get("name", "") for artist in album.get("artists", []))
        return SpotifyPlayTarget(
            uri=album["uri"],
            mode="context",
            label=f"{album.get('name', 'album')} by {artists}".strip(),
        )

    track = best_track[1]
    artists = ", ".join(artist.get("name", "") for artist in track.get("artists", []))
    return SpotifyPlayTarget(
        uri=track["uri"],
        mode="track",
        label=f"{track.get('name', 'track')} by {artists}".strip(),
    )


def _choose_device(config: AssistantConfig, access_token: str) -> str:
    devices = _get_json(access_token, "/me/player/devices").get("devices", [])
    if not devices:
        raise SpotifyAuthError("No active Spotify devices found. Open Spotify on your desktop first.")

    preferred_keywords = [item.lower() for item in config.spotify_device_keywords]
    active_devices = sorted(devices, key=lambda item: (not item.get("is_active", False), item.get("name", "")))
    for device in active_devices:
        lowered = f"{device.get('name', '')} {device.get('type', '')}".lower()
        if preferred_keywords and any(keyword in lowered for keyword in preferred_keywords):
            return device["id"]
    return active_devices[0]["id"]


def play_track_query(config: AssistantConfig, query: str) -> str:
    target = search_play_target(config, query)
    return play_spotify_uri(config, target.uri, target.mode, target.label)


def play_spotify_uri(config: AssistantConfig, uri: str, mode: str = "track", label: str | None = None) -> str:
    bundle = get_valid_token(config)
    device_id = _choose_device(config, bundle.access_token)

    _put_json(bundle.access_token, "/me/player", {"device_ids": [device_id], "play": True})
    if mode == "context":
        _put_json(bundle.access_token, "/me/player/play", {"context_uri": uri}, params={"device_id": device_id})
    else:
        _put_json(bundle.access_token, "/me/player/play", {"uris": [uri]}, params={"device_id": device_id})
    return label or uri
