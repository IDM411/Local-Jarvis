from __future__ import annotations

import json
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
import unicodedata


ACTION_TOKENS = {
    "open",
    "launch",
    "start",
    "run",
    "play",
    "close",
    "quit",
    "exit",
    "search",
    "google",
    "browse",
    "visit",
    "pause",
    "resume",
    "continue",
    "next",
    "previous",
    "skip",
    "turn",
    "volume",
    "mute",
    "unmute",
}


def _normalize_phrase(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in normalized)
    return " ".join(cleaned.split())


def _should_store_alias(kind: str, canonical_name: str, phrase: str) -> bool:
    normalized_phrase = _normalize_phrase(phrase)
    normalized_name = _normalize_phrase(canonical_name)
    if not normalized_phrase or not normalized_name or normalized_phrase == normalized_name:
        return False
    if "[unk]" in phrase.lower():
        return False

    phrase_tokens = normalized_phrase.split()
    if len(phrase_tokens) > 8:
        return False
    if any(token in ACTION_TOKENS for token in phrase_tokens):
        return False

    ratio = SequenceMatcher(None, normalized_phrase, normalized_name).ratio()
    if normalized_phrase in normalized_name or normalized_name in normalized_phrase:
        return True

    if kind == "songs":
        return ratio >= 0.72
    return ratio >= 0.6


@dataclass(slots=True)
class MemoryStore:
    path: Path
    usage: dict[str, dict[str, int]] = field(default_factory=lambda: {"apps": {}, "games": {}, "songs": {}, "bundles": {}, "folders": {}, "websites": {}})
    aliases: dict[str, dict[str, str]] = field(default_factory=lambda: {"apps": {}, "games": {}, "songs": {}, "bundles": {}, "folders": {}, "websites": {}})

    @classmethod
    def load(cls, path: Path) -> "MemoryStore":
        if not path.exists():
            store = cls(path=path)
            store.save()
            return store

        with path.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)

        return cls(
            path=path,
            usage=raw.get("usage", {"apps": {}, "games": {}, "songs": {}, "bundles": {}, "folders": {}, "websites": {}}),
            aliases=raw.get("aliases", {"apps": {}, "games": {}, "songs": {}, "bundles": {}, "folders": {}, "websites": {}}),
        )

    def save(self) -> None:
        payload = {"usage": self.usage, "aliases": self.aliases}
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def reinforce(self, kind: str, canonical_name: str, original_phrase: str | None = None) -> None:
        group = self.usage.setdefault(kind, {})
        group[canonical_name] = group.get(canonical_name, 0) + 1

        if original_phrase:
            phrase = original_phrase.strip().lower()
            if phrase and _should_store_alias(kind, canonical_name, phrase):
                self.aliases.setdefault(kind, {})[phrase] = canonical_name

        self.save()

    def get_weight(self, kind: str, canonical_name: str) -> int:
        return int(self.usage.get(kind, {}).get(canonical_name, 0))

    def resolve_alias(self, kind: str, phrase: str) -> str | None:
        raw_aliases = self.aliases.get(kind, {})
        direct = raw_aliases.get(phrase.strip().lower())
        if direct:
            return direct

        normalized_phrase = _normalize_phrase(phrase)
        if not normalized_phrase:
            return None
        for alias, canonical_name in raw_aliases.items():
            if _normalize_phrase(alias) == normalized_phrase:
                return canonical_name
        return None
