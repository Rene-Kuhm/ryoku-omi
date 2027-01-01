"""Unit test for real-time StreamingSileroVAD frame scoring."""

import numpy as np

from omi.adapters.audio_pipewire import StreamingSileroVAD


def test_silero_vad_scores_silence_low() -> None:
    vad = StreamingSileroVAD()
    silent_frame = np.zeros(StreamingSileroVAD.NUM_SAMPLES, dtype=np.int16).tobytes()
    probs = [vad.probability(silent_frame) for _ in range(5)]
    assert all(0.0 <= p <= 1.0 for p in probs)
    assert max(probs) < 0.2
