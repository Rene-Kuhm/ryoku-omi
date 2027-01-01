"""Sanitize markdown/technical assistant replies and split streaming text into speakable sentences."""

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
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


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


class SentenceBuffer:
    """Incrementally extracts speakable sentences from streaming markdown deltas.

    Skips fenced code blocks so TTS starts speaking immediately on the first
    complete prose sentence without ever reading code syntax aloud.
    """

    def __init__(self, *, min_chars: int = 24, max_spoken_chars: int = 650) -> None:
        self._min_chars = min_chars
        self._max_spoken_chars = max_spoken_chars
        self._emitted_chars = 0
        self._in_code_block = False
        self._fence_carry = ""
        self._buf = ""
        self.saw_code_block = False

    def push(self, delta: str) -> list[str]:
        if not delta or self._emitted_chars >= self._max_spoken_chars:
            return []

        stream = self._fence_carry + delta
        self._fence_carry = ""

        # Hold trailing backticks in case a ``` fence is split across deltas.
        if stream.endswith("``"):
            self._fence_carry = "``"
            stream = stream[:-2]
        elif stream.endswith("`"):
            self._fence_carry = "`"
            stream = stream[:-1]

        parts = stream.split("```")
        for idx, part in enumerate(parts):
            if idx > 0:
                self._in_code_block = not self._in_code_block
                self.saw_code_block = True
            if not self._in_code_block:
                self._buf += part

        return self._drain(flush=False)

    def flush(self) -> list[str]:
        if self._fence_carry and not self._in_code_block:
            self._buf += self._fence_carry
        self._fence_carry = ""
        out = self._drain(flush=True)
        if not out and self._emitted_chars == 0 and self.saw_code_block:
            self._emitted_chars += 34
            return ["Listo, revisa el codigo en pantalla."]
        return out

    def _drain(self, *, flush: bool) -> list[str]:
        emitted: list[str] = []
        if not self._buf:
            return emitted

        if flush:
            cleaned = sanitize_for_speech(
                self._buf, max_chars=max(40, self._max_spoken_chars - self._emitted_chars)
            )
            self._buf = ""
            if cleaned:
                self._emitted_chars += len(cleaned)
                emitted.append(cleaned)
            return emitted

        segments = _SENTENCE_SPLIT_RE.split(self._buf)
        if len(segments) <= 1:
            return emitted

        # Keep the last (potentially incomplete) segment in the buffer.
        self._buf = segments[-1]
        pending = ""
        for raw_seg in segments[:-1]:
            cleaned = sanitize_for_speech(raw_seg, max_chars=260)
            if not cleaned:
                continue
            pending = f"{pending} {cleaned}".strip() if pending else cleaned
            if len(pending) >= self._min_chars:
                remaining = self._max_spoken_chars - self._emitted_chars
                if remaining <= 0:
                    pending = ""
                    break
                chunk = sanitize_for_speech(pending, max_chars=remaining)
                if chunk:
                    self._emitted_chars += len(chunk)
                    emitted.append(chunk)
                pending = ""

        if pending:
            self._buf = f"{pending} {self._buf}".strip() if self._buf else pending
        return emitted
