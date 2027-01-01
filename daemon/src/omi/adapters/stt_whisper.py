"""Local Spanish speech-to-text adapter backed by faster-whisper with Rioplatense hotwords."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import numpy as np

from omi.domain.rioplatense import load_rioplatense_kb, repair_asr_rioplatense

log = logging.getLogger(__name__)

_SPANISH_INITIAL_PROMPT = (
    "Omi. Hola, Omi. Che Omi, abrime YouTube, decime qué día es hoy, "
    "fijate la temperatura, bajá el volumen. Asistente de voz en español rioplatense."
)


def filter_segments(segments: list[Any]) -> str:
    """Drop low-confidence, high-compression (repetitive), or no-speech Whisper hallucinations."""
    accepted: list[str] = []
    for seg in segments:
        text = str(getattr(seg, "text", "") or "").strip()
        if not text:
            continue
        no_speech = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
        avg_logprob = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
        comp_ratio = float(getattr(seg, "compression_ratio", 1.0) or 1.0)

        if no_speech > 0.65:
            log.debug("Dropped segment (no_speech_prob=%.2f): %r", no_speech, text)
            continue
        if avg_logprob < -1.05:
            log.debug("Dropped segment (avg_logprob=%.2f): %r", avg_logprob, text)
            continue
        if comp_ratio > 2.2:
            log.debug("Dropped segment (compression_ratio=%.2f): %r", comp_ratio, text)
            continue
        accepted.append(text)
    return " ".join(accepted).strip()


class FasterWhisperSTT:
    """Pre-warmable CPU int8 Faster-Whisper adapter tuned for Rioplatense Spanish."""

    def __init__(
        self,
        *,
        model_size: str = "small",
        compute_type: str = "int8",
        cpu_threads: int = 12,
        cache_dir: Path | None = None,
    ) -> None:
        self._model_size = model_size
        self._compute_type = compute_type
        self._cpu_threads = cpu_threads
        self._cache_dir = cache_dir
        self._model = None
        self._load_lock = asyncio.Lock()
        self._kb = load_rioplatense_kb()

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
                beam_size=2,
                temperature=0.0,
                repetition_penalty=1.1,
                no_repeat_ngram_size=3,
                no_speech_threshold=0.6,
                condition_on_previous_text=False,
                initial_prompt=_SPANISH_INITIAL_PROMPT if language == "es" else None,
                hotwords=self._kb.hotwords_string() if language == "es" else None,
            )
            raw_text = filter_segments(list(segments))
            return repair_asr_rioplatense(raw_text, self._kb) if language == "es" else raw_text

        return await asyncio.to_thread(_run)
