"""Unit tests for KokoroTTS WAV conversion, voice switching, and missing-model error."""

from __future__ import annotations

import io
import wave
from pathlib import Path

import numpy as np
import pytest

from omi.adapters.tts_kokoro import KokoroTTS, float_audio_to_wav_bytes


def test_float_audio_to_wav_bytes_produces_valid_mono_wav() -> None:
    samples = np.linspace(-0.5, 0.5, 2400, dtype=np.float32).reshape(1, -1)
    wav_bytes = float_audio_to_wav_bytes(samples, sample_rate=24000)
    assert len(wav_bytes) > 44
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.getnframes() == 2400


def test_kokoro_voice_setter() -> None:
    tts = KokoroTTS(
        model_path=Path("/tmp/kokoro.onnx"),
        voices_path=Path("/tmp/voices.bin"),
        voice="em_alex",
    )
    assert tts.voice_name == "em_alex"
    tts.set_voice("em_santa")
    assert tts.voice_name == "em_santa"


async def test_kokoro_missing_model_raises_clear_error(tmp_path: Path) -> None:
    tts = KokoroTTS(
        model_path=tmp_path / "missing.onnx",
        voices_path=tmp_path / "missing.bin",
    )
    with pytest.raises(FileNotFoundError):
        await tts.warmup()
