"""Local Spanish text-to-speech adapter backed by Piper ONNX."""

from __future__ import annotations

import asyncio
import io
import logging
import wave
from pathlib import Path

log = logging.getLogger(__name__)


class PiperTTS:
    """Pre-warmable Piper TTS adapter returning in-memory WAV bytes."""

    def __init__(self, *, model_path: Path) -> None:
        self._model_path = model_path
        self._voice = None
        self._load_lock = asyncio.Lock()

    async def warmup(self) -> None:
        await self._ensure_voice()

    async def _ensure_voice(self):
        if self._voice is not None:
            return self._voice
        async with self._load_lock:
            if self._voice is not None:
                return self._voice
            if not self._model_path.is_file():
                raise FileNotFoundError(
                    f"Piper voice model not found at {self._model_path}. "
                    "Run scripts/download-models.sh to fetch it."
                )

            def _load():
                import importlib

                try:
                    mod = importlib.import_module("piper_tts.voice")
                except ImportError:
                    mod = importlib.import_module("piper.voice")

                log.info("Loading Piper voice model from %s", self._model_path)
                return mod.PiperVoice.load(str(self._model_path))

            self._voice = await asyncio.to_thread(_load)
            return self._voice

    async def synthesize(self, text: str) -> bytes:
        clean = text.strip()
        if not clean:
            return b""
        voice = await self._ensure_voice()

        def _run() -> bytes:
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav_file:
                if hasattr(voice, "synthesize_wav"):
                    voice.synthesize_wav(clean, wav_file)
                else:
                    voice.synthesize(clean, wav_file)
            return buf.getvalue()

        return await asyncio.to_thread(_run)
