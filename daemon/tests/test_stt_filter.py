"""Unit tests for Whisper hallucination segment filtering."""

from types import SimpleNamespace

from omi.adapters.stt_whisper import filter_segments


def test_filter_segments_drops_hallucinations_and_keeps_valid_spanish() -> None:
    segments = [
        SimpleNamespace(
            text="¡No, no, no! ¡No, no, no!", no_speech_prob=0.1, avg_logprob=-0.4, compression_ratio=2.8
        ),
        SimpleNamespace(
            text="Te de las estrellas.", no_speech_prob=0.2, avg_logprob=-1.35, compression_ratio=1.2
        ),
        SimpleNamespace(text="Gracias.", no_speech_prob=0.82, avg_logprob=-0.5, compression_ratio=1.1),
        SimpleNamespace(
            text="Hola, Omi. ¿Qué día es hoy?",
            no_speech_prob=0.05,
            avg_logprob=-0.25,
            compression_ratio=1.15,
        ),
    ]
    assert filter_segments(segments) == "Hola, Omi. ¿Qué día es hoy?"
