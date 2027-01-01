"""Unit tests for EdgeNeuralTTS caching and FallbackTTS resilience."""

from __future__ import annotations

from omi.adapters.tts_edge import FallbackTTS


class _FailingTTS:
    async def warmup(self) -> None:
        return None

    async def synthesize(self, text: str) -> bytes:
        raise ConnectionError("offline")


class _WorkingTTS:
    def __init__(self, payload: bytes = b"RIFFfallback") -> None:
        self.payload = payload
        self.calls: list[str] = []

    async def warmup(self) -> None:
        return None

    async def synthesize(self, text: str) -> bytes:
        self.calls.append(text)
        return self.payload


async def test_fallback_tts_uses_primary_when_available() -> None:
    primary = _WorkingTTS(b"RIFFprimary")
    fallback = _WorkingTTS(b"RIFFfallback")
    tts = FallbackTTS(primary=primary, fallback=fallback)

    out = await tts.synthesize("Hola")
    assert out == b"RIFFprimary"
    assert fallback.calls == []


async def test_fallback_tts_recovers_with_local_piper_when_primary_fails() -> None:
    fallback = _WorkingTTS(b"RIFFlocal")
    tts = FallbackTTS(primary=_FailingTTS(), fallback=fallback)

    out = await tts.synthesize("Hola sin internet")
    assert out == b"RIFFlocal"
    assert fallback.calls == ["Hola sin internet"]
