"""Local Spanish speech-to-text adapter backed by faster-whisper."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

_SPANISH_INITIAL_PROMPT = "Omi. Hola, Omi. Oye, Omi. Asistente Omi en español. Workspace, volumen, Gentle Shell."


class FasterWhisperSTT:
    """Pre-warmable CPU int8 Faster-Whisper adapter tuned for low-latency Spanish."""

    def __init__(
        self,
        *,
        model_size: str = "small",
        compute_type: str = "int8",
        cpu_threads: int = 8,
        cache_dir: Path | None = None,
    ) -> None:
        self._model_size = model_size
        self._compute_type = compute_type
        self._cpu_threads = cpu_threads
        self._cache_dir = cache_dir
        self._model = None
        self._load_lock = asyncio.Lock()

    async def warmup(self) -> None:
        await self._ensure_model()

    async def _ensure_model(self):
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is not None:
                return self._model

            def _load():
                from faster_whisper import WhisperModel

                download_root = str(self._cache_dir) if self._cache_dir else None
                if self._cache_dir:
                    self._cache_dir.mkdir(parents=True, exist_ok=True)
                log.info(
                    "Loading Faster-Whisper model=%s compute=%s threads=%s",
                    self._model_size,
                    self._compute_type,
                    self._cpu_threads,
                )
                try:
                    return WhisperModel(
                        self._model_size,
                        device="cpu",
                        compute_type=self._compute_type,
                        cpu_threads=self._cpu_threads,
                        download_root=download_root,
                        local_files_only=True,
                    )
                except Exception:
                    return WhisperModel(
                        self._model_size,
                        device="cpu",
                        compute_type=self._compute_type,
                        cpu_threads=self._cpu_threads,
                        download_root=download_root,
                        local_files_only=False,
                    )

            self._model = await asyncio.to_thread(_load)
            return self._model

    async def transcribe(self, pcm_16k_mono: bytes, *, language: str = "es") -> str:
        if not pcm_16k_mono:
            return ""
        usable = len(pcm_16k_mono) - (len(pcm_16k_mono) % 2)
        if usable <= 0:
            return ""

        model = await self._ensure_model()

        def _run() -> str:
            audio = np.frombuffer(pcm_16k_mono[:usable], dtype=np.int16).astype(np.float32) / 32768.0
            segments, _info = model.transcribe(
                audio,
                language=language,
                vad_filter=False,
                beam_size=1,
                condition_on_previous_text=False,
                initial_prompt=_SPANISH_INITIAL_PROMPT if language == "es" else None,
            )
            return " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()

        return await asyncio.to_thread(_run)
