"""Local Kokoro-82M ONNX Spanish TTS adapter (em_alex / em_santa male voices)."""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from pathlib import Path
from typing import Any

from omi.adapters.tts_supertonic import float_audio_to_wav_bytes

log = logging.getLogger(__name__)


class KokoroTTS:
    """Pre-warmable CPU ONNX Kokoro-82M TTS adapter with selectable Spanish voices."""

    def __init__(
        self,
        *,
        model_path: Path,
        voices_path: Path,
        voice: str = "em_alex",
        language: str = "es",
        speed: float = 1.05,
        cache_size: int = 64,
    ) -> None:
        self._model_path = model_path
        self._voices_path = voices_path
        self._voice = voice
        self._language = language
        self._speed = speed
        self._cache_size = max(0, cache_size)
        self._cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._kokoro: Any = None
        self._load_lock = asyncio.Lock()

    @property
    def voice_name(self) -> str:
        return self._voice

    def set_voice(self, voice: str) -> None:
        clean = voice.strip()
        if clean:
            self._voice = clean

    async def warmup(self) -> None:
        await self._ensure_loaded()

    async def _ensure_loaded(self) -> Any:
        if self._kokoro is not None:
            return self._kokoro
        async with self._load_lock:
            if self._kokoro is not None:
                return self._kokoro
            if not self._model_path.is_file() or not self._voices_path.is_file():
                raise FileNotFoundError(f"Kokoro ONNX model files missing at {self._model_path.parent}")

            def _load() -> Any:
                from kokoro_onnx import Kokoro

                log.info("Loading Kokoro-82M ONNX from %s (voice=%s)", self._model_path, self._voice)
                return Kokoro(str(self._model_path), str(self._voices_path))

            self._kokoro = await asyncio.to_thread(_load)
            return self._kokoro

    async def synthesize(self, text: str) -> bytes:
        clean = text.strip()
        if not clean:
            return b""

        cache_key = (self._voice, clean)
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]

        kokoro = await self._ensure_loaded()

        def _run() -> bytes:
            samples, sample_rate = kokoro.create(
                clean,
                voice=self._voice,
                speed=self._speed,
                lang=self._language,
            )
            return float_audio_to_wav_bytes(samples, sample_rate=int(sample_rate))

        wav_bytes = await asyncio.to_thread(_run)
        if self._cache_size > 0 and len(clean) <= 100 and wav_bytes:
            self._cache[cache_key] = wav_bytes
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return wav_bytes
