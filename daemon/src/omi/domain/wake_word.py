"""Wake-word matching for hands-free Spanish voice commands."""

from __future__ import annotations

import re
import unicodedata

# Core wake tokens: "Omi" (+ common Whisper base Spanish phonetic variants) and
# native Spanish "asistente" (which Whisper transcribes cleanly in Spanish).
_WAKE_TOKEN = r"(?:omi|homi|ohmi|ommy|omy|omni|oni|umi|momi|home|asistente)"
_GREETING = r"(?:hola|oye|hey|che|ok|okay|okey|eh)"
_SEP = r"[\s,.:;!?¡¿-]+"

# Match at the START of the utterance (tolerates commas after greeting, keeps leading ¿ of next question):
_START_WAKE_RE = re.compile(
    rf"^(?:"
    rf"(?:{_GREETING}{_SEP})?{_WAKE_TOKEN}"
    rf"|{_GREETING}{_SEP}(?:a\s+)?(?:mi|mis|amigos?)"
    rf"|o\s+(?:mi|me)"
    rf")\b[\s,.:;!-]*",
    re.IGNORECASE,
)

# Also match vocative wake word at the END of an utterance:
#   "¿Me escuchas, Omi?" / "Cambia al escritorio 2, Omi."
_END_WAKE_RE = re.compile(
    rf"[\s,.:;!?¡¿-]+{_WAKE_TOKEN}[\s,.:;!?¡¿-]*$",
    re.IGNORECASE,
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _slice_by_norm_bounds(original: str, norm_start: int, norm_end: int) -> str:
    """Slice original string using character offsets measured on accent-stripped text."""
    if norm_start >= norm_end:
        return ""
    raw_start = len(original)
    raw_end = len(original)
    norm_seen = 0
    found_start = False
    for idx, ch in enumerate(original):
        if not found_start and norm_seen >= norm_start:
            raw_start = idx
            found_start = True
        norm_seen += len(_strip_accents(ch))
        if norm_seen >= norm_end:
            raw_end = idx + 1
            break
    if not found_start:
        return ""
    return original[raw_start:raw_end]


# Avoid false wake triggers on self-references like "Soy Omi" / "Es Omi".
_NON_WAKE_PREFIXES = frozenset({"soy", "es", "era", "fue", "se llama"})


def extract_wake_command(utterance: str) -> tuple[bool, str]:
    """Check if an utterance invokes the assistant ('Omi' or 'Asistente').

    Returns (matched, remaining_command_text).
    """
    raw = utterance.strip()
    if not raw:
        return False, ""

    # Check start match on quote/exclamation-trimmed text
    start_raw = raw.lstrip("¡\"'“”‘’ ")
    start_norm = _strip_accents(start_raw)
    if match := _START_WAKE_RE.match(start_norm):
        tail = _slice_by_norm_bounds(start_raw, match.end(), len(start_norm))
        remainder = tail.strip(" ,.:;-")
        return True, remainder

    # Check end vocative match preserving original leading '¿'
    end_raw = raw.lstrip("\"'“”‘’ ")
    end_norm = _strip_accents(end_raw)
    if match := _END_WAKE_RE.search(end_norm):
        head = _slice_by_norm_bounds(end_raw, 0, match.start())
        remainder = head.strip(" ,.:;-")
        if _strip_accents(remainder).lower() in _NON_WAKE_PREFIXES:
            return False, ""
        if remainder.startswith("¿") and not remainder.endswith("?"):
            remainder += "?"
        return True, remainder

    return False, ""
