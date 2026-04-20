from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import unicodedata

from jarvis_local.config import TargetEntry
from jarvis_local.memory import MemoryStore

GENERIC_SINGLE_WORDS = {
    "game",
    "app",
    "launcher",
    "updater",
    "helper",
    "support",
    "reporter",
    "private",
}


@dataclass(slots=True)
class MatchResult:
    name: str
    score: float


@lru_cache(maxsize=2048)
def _normalize_text(text: str, *, ascii_fold: bool = False) -> str:
    normalized = unicodedata.normalize("NFKC", text).lower()
    if ascii_fold:
        normalized = unicodedata.normalize("NFKD", normalized).encode("ascii", "ignore").decode("ascii")
    cleaned = "".join(char if char.isalnum() or char.isspace() else " " for char in normalized)
    return " ".join(cleaned.split())


@lru_cache(maxsize=2048)
def _build_variants(text: str) -> frozenset[str]:
    base = _normalize_text(text)
    folded = _normalize_text(text, ascii_fold=True)
    variants = {variant for variant in (base, folded) if variant}
    variants.update(variant.replace(" ", "") for variant in tuple(variants) if " " in variant)
    return frozenset(variants)


def _score(needle_variants: set[str], candidate_variants: set[str]) -> float:
    best = 0.0
    for needle in needle_variants:
        for candidate in candidate_variants:
            if not needle or not candidate:
                continue
            if needle == candidate:
                return 1.05
            if needle in candidate or candidate in needle:
                best = max(best, 0.93)

            needle_tokens = set(needle.split())
            candidate_tokens = set(candidate.split())
            if needle_tokens and candidate_tokens:
                overlap = len(needle_tokens & candidate_tokens) / max(len(needle_tokens), len(candidate_tokens))
                best = max(best, 0.45 + overlap * 0.4)

            best = max(best, SequenceMatcher(None, needle, candidate).ratio())
    return best


def _best_token_overlap(needle_variants: set[str], candidate_variants: set[str]) -> float:
    best = 0.0
    for needle in needle_variants:
        needle_tokens = set(needle.split())
        if not needle_tokens:
            continue
        for candidate in candidate_variants:
            candidate_tokens = set(candidate.split())
            if not candidate_tokens:
                continue
            overlap = len(needle_tokens & candidate_tokens) / max(len(needle_tokens), len(candidate_tokens))
            best = max(best, overlap)
    return best


def _resolve_memory_alias(memory: MemoryStore, kind: str, phrase: str, choices: dict[str, TargetEntry] | dict[str, list[str]]) -> str | None:
    remembered = memory.resolve_alias(kind, phrase)
    if remembered and remembered in choices:
        return remembered

    normalized_phrase_variants = _build_variants(phrase)
    for alias, canonical_name in memory.aliases.get(kind, {}).items():
        if canonical_name not in choices:
            continue
        if normalized_phrase_variants & _build_variants(alias):
            return canonical_name
    return None


def match_name(
    phrase: str,
    choices: dict[str, TargetEntry] | dict[str, list[str]],
    memory: MemoryStore,
    kind: str,
) -> MatchResult | None:
    normalized = phrase.strip()
    if not normalized:
        return None

    raw_tokens = normalized.lower().split()
    if len(raw_tokens) == 1 and raw_tokens[0] in GENERIC_SINGLE_WORDS:
        return None

    remembered = _resolve_memory_alias(memory, kind, normalized, choices)
    if remembered and remembered in choices:
        return MatchResult(name=remembered, score=1.2)

    normalized_variants = _build_variants(normalized)
    if len(raw_tokens) == 1 and len(raw_tokens[0]) <= 2:
        return None

    needle_variants = normalized_variants
    best: MatchResult | None = None
    for canonical_name, payload in choices.items():
        variants = [canonical_name]
        if isinstance(payload, TargetEntry):
            variants.extend(payload.aliases)
            variants.extend(payload.spoken_aliases)

        candidate_variants: set[str] = set()
        for variant in variants:
            candidate_variants.update(_build_variants(variant))

        score = _score(needle_variants, candidate_variants)
        score += min(memory.get_weight(kind, canonical_name) * 0.03, 0.2)

        if best is None or score > best.score:
            best = MatchResult(name=canonical_name, score=score)

    if not best:
        return None

    token_count = len(raw_tokens)
    max_token_len = max((len(token) for token in raw_tokens), default=0)
    best_payload = choices.get(best.name)
    best_variants = {best.name}
    if isinstance(best_payload, TargetEntry):
        best_variants.update(best_payload.aliases)
        best_variants.update(best_payload.spoken_aliases)
    candidate_variants: set[str] = set()
    for variant in best_variants:
        candidate_variants.update(_build_variants(variant))

    if token_count == 1 and not (needle_variants & candidate_variants):
        return None

    token_overlap = _best_token_overlap(needle_variants, candidate_variants)

    threshold = 0.58
    if token_count == 1:
        if max_token_len <= 2:
            threshold = 1.01
        elif max_token_len <= 4:
            threshold = 0.9 if token_overlap < 1.0 else 0.72
        else:
            threshold = 0.78 if token_overlap < 0.5 else 0.68
    elif token_overlap == 0:
        threshold = 0.76

    if best.score >= threshold:
        return best
    return None
