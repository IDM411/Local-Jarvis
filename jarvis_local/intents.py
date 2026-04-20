from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from jarvis_local.config import AssistantConfig
from jarvis_local.matcher import match_name
from jarvis_local.memory import MemoryStore


OPEN_WORDS = ("open", "launch", "start", "run")
PLAY_WORDS = ("play", "start song", "put on")
CLOSE_WORDS = ("close", "quit", "exit", "stop")
SEARCH_WORDS = ("search for", "google", "look up")
BROWSE_WORDS = ("browse to", "go to", "visit", "open website")
NEWS_WORDS = ("latest news", "world news", "news", "news about", "latest news about", "latest news on")
YOUTUBE_MUSIC_WORDS = ("play on youtube", "search youtube for", "youtube")
SPOTIFY_MUSIC_WORDS = ("play on spotify", "search spotify for", "spotify")
VOLUME_UP_WORDS = ("turn the volume up", "volume up", "increase volume", "raise volume", "make it louder")
VOLUME_DOWN_WORDS = ("turn the volume down", "volume down", "decrease volume", "lower volume", "make it quieter")
VOLUME_MUTE_WORDS = ("mute", "mute volume", "silence", "turn sound off", "unmute", "turn sound on")
MEDIA_PAUSE_WORDS = ("pause", "pause music", "pause song", "pause playback")
MEDIA_RESUME_WORDS = ("resume", "resume music", "continue music", "continue playback", "play music")
MEDIA_NEXT_WORDS = ("next", "next song", "skip", "skip song", "next track")
MEDIA_PREVIOUS_WORDS = ("previous", "previous song", "last song", "back a song", "previous track")
FILLER_PREFIXES = (
    "jarvis ",
    "please ",
    "can you ",
    "could you ",
    "would you ",
    "for me ",
)
TRAILING_FILLERS = (" please", " for me", " thanks", " thank you")
SERVICE_PATTERNS = {
    "spotify": re.compile(r"\b(?:spotify|spotif[iy]|spot a fi|spot a fy|spot if i|spot of i|spot of fy)\b"),
    "youtube": re.compile(r"\b(?:youtube|you tube|yt music|youtube music|yt)\b"),
}
PHRASING_REWRITES: tuple[tuple[str, str], ...] = (
    (r"\bopen up\b", "open"),
    (r"\bbring up\b", "open"),
    (r"\bpull up\b", "open"),
    (r"\bfire up\b", "open"),
    (r"\bboot up\b", "open"),
    (r"\bstart up\b", "open"),
    (r"\bload up\b", "open"),
    (r"\bclose out of\b", "close"),
    (r"\bclose out\b", "close"),
    (r"\bclose down\b", "close"),
    (r"\bshut down\b", "close"),
    (r"\bend task\b", "close"),
    (r"\bkill\b", "close"),
    (r"\bthrow on\b", "play"),
    (r"\bput on\b", "play"),
    (r"\bqueue up\b", "play"),
    (r"\bplay me\b", "play"),
    (r"\bstart playing\b", "play"),
    (r"\bsearch up\b", "search for"),
    (r"\bsearch the web for\b", "search for"),
    (r"\blook for\b", "search for"),
    (r"\bfind me\b", "search for"),
    (r"\bwhat(?:'s| is) the latest news on\b", "latest news on"),
    (r"\bwhat(?:'s| is) the news on\b", "news about"),
    (r"\bwhat(?:'s| is) happening with\b", "news about"),
    (r"\bwhat(?:'s| is) going on with\b", "news about"),
    (r"\btell me the latest news on\b", "latest news on"),
    (r"\btell me the latest news about\b", "latest news about"),
    (r"\btell me the news about\b", "news about"),
    (r"\bread me the latest news on\b", "latest news on"),
    (r"\bread me the latest news about\b", "latest news about"),
    (r"\bread me the news about\b", "news about"),
    (r"\btell me the news\b", "latest news"),
    (r"\bread me the news\b", "latest news"),
    (r"\btake me to\b", "browse to"),
    (r"\bhead to\b", "browse to"),
    (r"\bgo on\b", "browse to"),
    (r"\bturn it up\b", "volume up"),
    (r"\bbump it up\b", "volume up"),
    (r"\bmake it louder\b", "volume up"),
    (r"\bturn it down\b", "volume down"),
    (r"\blower it\b", "volume down"),
    (r"\bmake it quieter\b", "volume down"),
    (r"\bgo to the next song\b", "next song"),
    (r"\bskip this\b", "next song"),
    (r"\bgo back\b", "previous song"),
    (r"\bgo to the previous song\b", "previous song"),
)
ACTION_SPLIT_PATTERN = re.compile(
    r"\s+(?:and then|then|and)\s+(?="
    r"(?:open|launch|start|run|play|close|quit|exit|search(?:\s+for)?|google|look up|browse to|go to|visit|"
    r"pause|resume|continue|next|previous|skip|turn|volume|mute|unmute)\b"
    r")"
)


@dataclass(slots=True)
class Intent:
    action: str
    apps: list[tuple[str, str]] = field(default_factory=list)
    games: list[tuple[str, str]] = field(default_factory=list)
    songs: list[tuple[str, str]] = field(default_factory=list)
    bundles: list[tuple[str, str]] = field(default_factory=list)
    websites: list[tuple[str, str]] = field(default_factory=list)
    folders: list[tuple[str, str]] = field(default_factory=list)
    query: str = ""
    music_service: str = ""
    amount: int = 0
    open_direct: bool = False


def _split_targets(chunk: str) -> list[str]:
    pieces = re.split(r"\s*(?:,| and | then | & | plus )\s*", chunk)
    return [piece.strip().lower() for piece in pieces if piece.strip()]


def _strip_leading_verb(text: str, verbs: tuple[str, ...]) -> str:
    output = text.strip().lower()
    for verb in verbs:
        if output.startswith(verb + " "):
            return output[len(verb) + 1 :].strip()
    return output


def _normalize_request(text: str, assistant_name: str) -> str:
    cleaned = " ".join(text.lower().split())
    if assistant_name:
        for prefix in (f"{assistant_name.lower()} ", f"hey {assistant_name.lower()} "):
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
    changed = True
    while changed:
        changed = False
        for prefix in FILLER_PREFIXES:
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix) :].strip()
                changed = True
        for suffix in TRAILING_FILLERS:
            if cleaned.endswith(suffix):
                cleaned = cleaned[: -len(suffix)].strip()
                changed = True
    for pattern, replacement in PHRASING_REWRITES:
        cleaned = re.sub(pattern, replacement, cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned


def _extract_trailing_service_query(text: str, service: str) -> str | None:
    normalized = text.strip().lower()
    service_pattern = SERVICE_PATTERNS[service]
    for connector in ("on", "in", "through", "using", "with", "via"):
        match = re.search(rf"^(.*?)(?:\s+{connector}\s+)({service_pattern.pattern})$", normalized)
        if match:
            query = match.group(1).strip()
            if query:
                return query
    bare_match = re.search(rf"^(.*?)\s+({service_pattern.pattern})$", normalized)
    if bare_match:
        query = bare_match.group(1).strip()
        if query:
            return query
    return None


def _contains_service(text: str, service: str) -> bool:
    return SERVICE_PATTERNS[service].search(text.strip().lower()) is not None


def _normalize_alias(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in normalized)
    return " ".join(cleaned.split())


def _match_explicit_song_command(
    phrase: str,
    config: AssistantConfig,
    memory: MemoryStore,
) -> tuple[str, str] | None:
    normalized_phrase = _normalize_alias(phrase)
    if not normalized_phrase:
        return None

    remembered = memory.resolve_alias("songs", phrase)
    if remembered and remembered in config.songs:
        entry = config.songs[remembered]
        variants = [remembered, *entry.aliases, *entry.spoken_aliases]
        if normalized_phrase in {_normalize_alias(variant) for variant in variants}:
            return remembered, phrase

    for canonical_name, entry in config.songs.items():
        variants = [canonical_name, *entry.aliases, *entry.spoken_aliases]
        if normalized_phrase in {_normalize_alias(variant) for variant in variants}:
            return canonical_name, phrase
    return None


def _best_target_match(
    piece: str,
    config: AssistantConfig,
    memory: MemoryStore,
) -> tuple[str, str] | None:
    for kind, choices in (
        ("bundles", config.bundles),
        ("apps", config.apps),
        ("games", config.games),
        ("folders", config.folders),
        ("websites", config.websites),
        ("songs", config.songs),
    ):
        match = match_name(piece, choices, memory, kind)
        if match:
            return kind, match.name
    return None


def _append_target_match(
    intent: Intent,
    piece: str,
    config: AssistantConfig,
    memory: MemoryStore,
) -> bool:
    best_match = _best_target_match(piece, config, memory)
    if not best_match:
        return False

    kind, name = best_match
    if kind == "bundles":
        intent.bundles.append((name, piece))
    elif kind == "apps":
        intent.apps.append((name, piece))
    elif kind == "games":
        intent.games.append((name, piece))
    elif kind == "folders":
        intent.folders.append((name, piece))
    elif kind == "websites":
        intent.websites.append((name, piece))
    elif kind == "songs":
        intent.songs.append((name, piece))
    else:
        return False
    return True


def _split_compound_target_piece(piece: str, config: AssistantConfig, memory: MemoryStore) -> list[str]:
    tokens = [token for token in piece.strip().lower().split() if token]
    if len(tokens) < 2:
        return [piece]

    resolved: list[str] = []
    index = 0
    while index < len(tokens):
        best_match: str | None = None
        best_end = index + 1
        for end in range(len(tokens), index, -1):
            candidate = " ".join(tokens[index:end]).strip()
            matched = _best_target_match(candidate, config, memory)
            if not matched:
                continue
            candidate_token_count = len(candidate.split())
            score = match_name(candidate, getattr(config, matched[0]), memory, matched[0]).score
            if candidate_token_count > 1 and score < 1.0:
                continue
            best_match = candidate
            best_end = end
            break
        if best_match is not None:
            resolved.append(best_match)
            index = best_end
        else:
            index += 1

    return resolved or [piece]


def _collect_targets(
    requested: list[str],
    config: AssistantConfig,
    memory: MemoryStore,
    action: str,
) -> Intent:
    intent = Intent(action=action)
    for piece in requested:
        expanded_pieces = _split_compound_target_piece(piece, config, memory)
        if len(expanded_pieces) > 1:
            for expanded_piece in expanded_pieces:
                _append_target_match(intent, expanded_piece, config, memory)
            continue
        if _append_target_match(intent, piece, config, memory):
            continue
        for expanded_piece in expanded_pieces:
            _append_target_match(intent, expanded_piece, config, memory)
    return intent


def _infer_volume_amount(cleaned: str, default: int = 10) -> int:
    if any(token in cleaned for token in ("a lot", "way", "much")):
        return 20
    if any(token in cleaned for token in ("a bit", "little", "slightly", "just a little", "just a bit")):
        return 6
    return default


def _parse_single_intent(cleaned: str, config: AssistantConfig, memory: MemoryStore) -> Intent | None:
    if not cleaned:
        return None

    if cleaned in VOLUME_MUTE_WORDS:
        if cleaned in ("unmute", "turn sound on"):
            return Intent(action="volume_unmute")
        return Intent(action="volume_mute")

    if cleaned in MEDIA_PAUSE_WORDS:
        return Intent(action="media_pause")

    if cleaned in MEDIA_RESUME_WORDS:
        return Intent(action="media_resume")

    if cleaned in MEDIA_NEXT_WORDS:
        return Intent(action="media_next")

    if cleaned in MEDIA_PREVIOUS_WORDS:
        return Intent(action="media_previous")

    volume_up_chunk = _strip_leading_verb(cleaned, VOLUME_UP_WORDS)
    if volume_up_chunk != cleaned or cleaned in VOLUME_UP_WORDS:
        amount = _infer_volume_amount(cleaned, 10)
        return Intent(action="volume_up", amount=amount)

    volume_down_chunk = _strip_leading_verb(cleaned, VOLUME_DOWN_WORDS)
    if volume_down_chunk != cleaned or cleaned in VOLUME_DOWN_WORDS:
        amount = _infer_volume_amount(cleaned, 10)
        return Intent(action="volume_down", amount=amount)

    search_chunk = _strip_leading_verb(cleaned, SEARCH_WORDS)
    if search_chunk != cleaned and search_chunk:
        return Intent(action="web_search", query=search_chunk)

    if cleaned in ("latest news", "world news", "news"):
        return Intent(action="news_search", query="world")

    for prefix in ("latest news about ", "latest news on ", "news about "):
        if cleaned.startswith(prefix):
            query = cleaned[len(prefix) :].strip()
            if query:
                return Intent(action="news_search", query=query)

    browse_chunk = _strip_leading_verb(cleaned, BROWSE_WORDS)
    if browse_chunk != cleaned and browse_chunk:
        website_match = match_name(browse_chunk, config.websites, memory, "websites")
        if website_match:
            return Intent(action="open_targets", websites=[(website_match.name, browse_chunk)])
        return Intent(action="web_search", query=browse_chunk, open_direct=True)

    youtube_chunk = _strip_leading_verb(cleaned, YOUTUBE_MUSIC_WORDS)
    if youtube_chunk != cleaned and youtube_chunk:
        return Intent(action="music_search", query=youtube_chunk, music_service="youtube")

    spotify_chunk = _strip_leading_verb(cleaned, SPOTIFY_MUSIC_WORDS)
    if spotify_chunk != cleaned and spotify_chunk:
        return Intent(action="music_search", query=spotify_chunk, music_service="spotify")

    song_chunk = _strip_leading_verb(cleaned, PLAY_WORDS)
    if song_chunk != cleaned:
        spotify_query = _extract_trailing_service_query(song_chunk, "spotify")
        if spotify_query is not None:
            explicit_song = _match_explicit_song_command(spotify_query, config, memory)
            if explicit_song:
                return Intent(action="play_song", songs=[explicit_song], music_service="spotify")
            return Intent(action="music_search", query=spotify_query, music_service="spotify")

        youtube_query = _extract_trailing_service_query(song_chunk, "youtube")
        if youtube_query is not None:
            song_match = match_name(youtube_query, config.songs, memory, "songs")
            if song_match:
                return Intent(action="play_song", songs=[(song_match.name, youtube_query)], music_service="youtube")
            return Intent(action="music_search", query=youtube_query, music_service="youtube")

        if _contains_service(song_chunk, "spotify"):
            spotify_query = SERVICE_PATTERNS["spotify"].sub(" ", song_chunk)
            spotify_query = " ".join(spotify_query.split()).strip()
            if spotify_query:
                explicit_song = _match_explicit_song_command(spotify_query, config, memory)
                if explicit_song:
                    return Intent(action="play_song", songs=[explicit_song], music_service="spotify")
                return Intent(action="music_search", query=spotify_query, music_service="spotify")

        if _contains_service(song_chunk, "youtube"):
            youtube_query = SERVICE_PATTERNS["youtube"].sub(" ", song_chunk)
            youtube_query = " ".join(youtube_query.split()).strip()
            if youtube_query:
                return Intent(action="music_search", query=youtube_query, music_service="youtube")

        song_match = match_name(song_chunk, config.songs, memory, "songs")
        if song_match:
            return Intent(action="play_song", songs=[(song_match.name, song_chunk)])
        return Intent(action="music_search", query=song_chunk, music_service="youtube")

    open_chunk = _strip_leading_verb(cleaned, OPEN_WORDS)
    if open_chunk != cleaned:
        intent = _collect_targets(_split_targets(open_chunk), config, memory, "open_targets")
        if intent.apps or intent.games or intent.songs or intent.bundles or intent.folders or intent.websites:
            return intent
        return None

    close_chunk = _strip_leading_verb(cleaned, CLOSE_WORDS)
    if close_chunk != cleaned:
        intent = _collect_targets(_split_targets(close_chunk), config, memory, "close_targets")
        if intent.apps or intent.games:
            return intent
        return None

    for piece in _split_targets(cleaned):
        app_match = match_name(piece, config.apps, memory, "apps")
        if app_match:
            return Intent(action="open_targets", apps=[(app_match.name, piece)])

        game_match = match_name(piece, config.games, memory, "games")
        if game_match:
            return Intent(action="open_targets", games=[(game_match.name, piece)])

        folder_match = match_name(piece, config.folders, memory, "folders")
        if folder_match:
            return Intent(action="open_targets", folders=[(folder_match.name, piece)])

        website_match = match_name(piece, config.websites, memory, "websites")
        if website_match:
            return Intent(action="open_targets", websites=[(website_match.name, piece)])

        song_match = match_name(piece, config.songs, memory, "songs")
        if song_match:
            return Intent(action="play_song", songs=[(song_match.name, piece)])

    return None


def _split_command_phrases(cleaned: str) -> list[str]:
    parts = [part.strip(" ,") for part in ACTION_SPLIT_PATTERN.split(cleaned) if part.strip(" ,")]
    return parts or [cleaned]


def parse_intent(text: str, config: AssistantConfig, memory: MemoryStore) -> Intent | None:
    intents = parse_intents(text, config, memory)
    return intents[0] if intents else None


def parse_intents(text: str, config: AssistantConfig, memory: MemoryStore) -> list[Intent]:
    cleaned = _normalize_request(text, config.assistant_name)
    if not cleaned:
        return []

    intents: list[Intent] = []
    for piece in _split_command_phrases(cleaned):
        intent = _parse_single_intent(piece, config, memory)
        if intent is not None:
            intents.append(intent)
    return intents

