"""Unit tests for SupertonicTTS WAV conversion and voice switching."""

from __future__ import annotations

import io
import wave

import numpy as np

from omi.adapters.tts_supertonic import SupertonicTTS, float_audio_to_wav_bytes


def test_float_audio_to_wav_bytes_produces_valid_44k_mono_wav() -> None:
    samples = np.linspace(-0.5, 0.5, 4410, dtype=np.float32).reshape(1, -1)
    wav_bytes = float_audio_to_wav_bytes(samples, sample_rate=44100)
    assert len(wav_bytes) > 44
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 44100
        assert wf.getnframes() == 4410


def test_supertonic_voice_setter_updates_active_preset() -> None:
    tts = SupertonicTTS(voice="M1")
    assert tts.voice_name == "M1"
    tts.set_voice("M3")
    assert tts.voice_name == "M3"
