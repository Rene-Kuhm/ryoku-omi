"""Local 44.1kHz Spanish male neural TTS adapter backed by Supertone Supertonic-3 ONNX."""

from __future__ import annotations

import asyncio
import io
import logging
import wave
from collections import OrderedDict
from typing import Any

import numpy as np

log = logging.getLogger(__name__)


def float_audio_to_wav_bytes(samples: np.ndarray, sample_rate: int = 44100) -> bytes:
    """Convert float32 waveform (shape (1, N) or (N,)) in [-1, 1] into 16-bit mono WAV bytes."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return b""
    clipped = np.clip(arr, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16)
    return buf.getvalue()


class SupertonicTTS:
    """Pre-warmable CPU ONNX Supertonic-3 TTS adapter with selectable M1-M5 male voices."""

    def __init__(
        self,
        *,
        model: str = "supertonic-3",
        voice: str = "M1",
        language: str = "es",
        total_steps: int = 8,
        speed: float = 1.05,
        threads: int = 8,
        cache_size: int = 64,
    ) -> None:
        self._model_name = model
        self._voice = voice
        self._language = language
        self._total_steps = max(4, min(16, total_steps))
        self._speed = speed
        self._threads = max(1, threads)
        self._cache_size = max(0, cache_size)
        self._cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._tts: Any = None
        self._styles: dict[str, Any] = {}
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
        if self._tts is not None:
            return self._tts
        async with self._load_lock:
            if self._tts is not None:
                return self._tts

            def _load() -> Any:
                from supertonic import TTS

                log.info(
                    "Loading Supertonic TTS model=%s voice=%s steps=%d threads=%d",
                    self._model_name,
                    self._voice,
                    self._total_steps,
                    self._threads,
                )
                tts = TTS(
                    model=self._model_name,
                    auto_download=True,
                    intra_op_num_threads=self._threads,
                )
                self._styles[self._voice] = tts.get_voice_style(voice_name=self._voice)
                return tts

            self._tts = await asyncio.to_thread(_load)
            return self._tts

    async def synthesize(self, text: str) -> bytes:
        clean = text.strip()
        if not clean:
            return b""

        cache_key = (self._voice, clean)
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]

        tts = await self._ensure_loaded()

        def _run() -> bytes:
            style = self._styles.get(self._voice)
            if style is None:
                style = tts.get_voice_style(voice_name=self._voice)
                self._styles[self._voice] = style
            wav_arr, _dur = tts.synthesize(
                clean,
                voice_style=style,
                total_steps=self._total_steps,
                speed=self._speed,
                lang=self._language,
            )
            sr = int(getattr(tts, "sample_rate", 44100))
            return float_audio_to_wav_bytes(wav_arr, sample_rate=sr)

        wav_bytes = await asyncio.to_thread(_run)
        if self._cache_size > 0 and len(clean) <= 100 and wav_bytes:
            self._cache[cache_key] = wav_bytes
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return wav_bytes
