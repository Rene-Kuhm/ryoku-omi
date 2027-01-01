"""Unit tests for KokoroTTS adapter configuration and voice switching."""

from __future__ import annotations

from pathlib import Path

import pytest

from omi.adapters.tts_kokoro import KokoroTTS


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
