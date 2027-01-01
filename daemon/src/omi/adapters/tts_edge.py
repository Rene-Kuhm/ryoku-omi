"""Natural Spanish male neural TTS adapter (Edge es-AR-TomasNeural) with local Piper fallback."""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict

from omi.domain.ports import TTSPort

log = logging.getLogger(__name__)


class EdgeNeuralTTS:
    """High-naturalness neural TTS (default: es-AR-TomasNeural, Argentine male) with LRU cache."""

    def __init__(
        self,
        *,
        voice: str = "es-AR-TomasNeural",
        rate: str = "+8%",
        timeout_s: float = 8.0,
        cache_size: int = 64,
    ) -> None:
        self._voice = voice
        self._rate = rate
        self._timeout_s = timeout_s
        self._cache_size = max(0, cache_size)
        self._cache: OrderedDict[str, bytes] = OrderedDict()

    def set_voice(self, voice: str) -> None:
        if voice.strip():
            self._voice = voice.strip()

    async def warmup(self) -> None:
        # No local weights to load; verify package import early.
        import edge_tts  # noqa: F401

    async def synthesize(self, text: str) -> bytes:
        clean = text.strip()
        if not clean:
            return b""

        if clean in self._cache:
            self._cache.move_to_end(clean)
            return self._cache[clean]

        mp3_bytes = await asyncio.wait_for(self._fetch_mp3(clean), timeout=self._timeout_s)
        if not mp3_bytes:
            return b""

        wav_bytes = await self._mp3_to_wav(mp3_bytes)
        if self._cache_size > 0 and len(clean) <= 90 and wav_bytes:
            self._cache[clean] = wav_bytes
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return wav_bytes

    async def _fetch_mp3(self, text: str) -> bytes:
        import edge_tts

        comm = edge_tts.Communicate(text, self._voice, rate=self._rate)
        buf = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buf.extend(chunk["data"])
        return bytes(buf)

    async def _mp3_to_wav(self, mp3_bytes: bytes) -> bytes:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-f",
            "wav",
            "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(mp3_bytes), timeout=5.0)
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg mp3->wav failed: {err or proc.returncode}")
        return stdout


class FallbackTTS:
    """Tries primary neural TTS first and falls back seamlessly to local offline TTS."""

    def __init__(self, *, primary: TTSPort, fallback: TTSPort) -> None:
        self._primary = primary
        self._fallback = fallback

    def set_voice(self, voice: str) -> None:
        setter = getattr(self._primary, "set_voice", None)
        if callable(setter):
            setter(voice)

    async def warmup(self) -> None:
        await asyncio.gather(self._primary.warmup(), self._fallback.warmup(), return_exceptions=True)

    async def synthesize(self, text: str) -> bytes:
        try:
            wav = await self._primary.synthesize(text)
            if wav:
                return wav
        except Exception as exc:
            log.warning("Primary TTS failed, falling back to local Piper voice: %s", exc)
        return await self._fallback.synthesize(text)
