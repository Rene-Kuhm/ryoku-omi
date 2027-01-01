"""Wake-word matching for hands-free Spanish voice commands."""

from __future__ import annotations

import re
import unicodedata

# Wake word prefixes at the start of an utterance.
# Tolerates polite Spanish greetings ("hola omi", "oye omi", "che omi") and
# common short Whisper near-homophones for "Omi" while avoiding false triggers
# on ordinary Spanish phrases like "a mi me parece...".
_WAKE_RE = re.compile(
    r"^(?:"
    r"(?:(?:hola|oye|hey|che|ok|okay|okey|eh)\s+)?(?:omi|homi|ohmi|ommy|omy|momi|omni)"
    r"|(?:hola|oye|hey|che)\s+(?:a\s+mi|a\s+mis|amigos?)"
    r")\b[\s,.:;!?¡¿-]*",
    re.IGNORECASE,
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def extract_wake_command(utterance: str) -> tuple[bool, str]:
    """Check if an utterance begins with the wake word ('Omi').

    Returns (matched, remaining_command_text).
    When the user says just 'Omi' or 'Hola Omi', returns (True, '').
    When the user says 'Omi, cambia al escritorio 2', returns (True, 'cambia al escritorio 2').
    """
    raw = utterance.strip()
    if not raw:
        return False, ""

    # Strip leading Spanish punctuation like '¡' or '¿' before matching.
    cleaned_raw = raw.lstrip("¡¿\"'“”‘’ ")
    norm = _strip_accents(cleaned_raw)
    match = _WAKE_RE.match(norm)
    if not match:
        return False, ""

    # Slice the original cleaned_raw by counting non-combining chars to preserve accents.
    norm_end = match.end()
    raw_idx = 0
    norm_seen = 0
    while raw_idx < len(cleaned_raw) and norm_seen < norm_end:
        ch = cleaned_raw[raw_idx]
        norm_seen += len(_strip_accents(ch))
        raw_idx += 1

    remainder = cleaned_raw[raw_idx:].strip(" ,.:;!?¡¿-")
    return True, remainder
