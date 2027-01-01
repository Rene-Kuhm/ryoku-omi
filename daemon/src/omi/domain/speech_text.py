"""Sanitize markdown/technical assistant replies into natural spoken text."""

from __future__ import annotations

import re

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_RAW_URL_RE = re.compile(r"https?://\S+")
_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_LIST_BULLET_RE = re.compile(r"(?m)^\s*[-*+]\s+")
_EMPHASIS_RE = re.compile(r"[*_~]+")
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_for_speech(text: str, *, max_chars: int = 420) -> str:
    """Convert rich markdown output into concise, speakable plain text."""
    if not text or not text.strip():
        return ""

    had_code = bool(_FENCED_CODE_RE.search(text))
    cleaned = _FENCED_CODE_RE.sub(" ", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _RAW_URL_RE.sub("", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _HEADING_RE.sub("", cleaned)
    cleaned = _LIST_BULLET_RE.sub("", cleaned)
    cleaned = _EMPHASIS_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()

    if not cleaned and had_code:
        return "Listo, revisa el codigo en pantalla."

    if len(cleaned) <= max_chars:
        return cleaned

    cut = cleaned[:max_chars]
    for sep in (". ", "! ", "? ", "; ", ", ", " "):
        idx = cut.rfind(sep)
        if idx >= max_chars // 2:
            return cut[: idx + (1 if sep.strip() else 0)].strip()
    return cut.strip()
