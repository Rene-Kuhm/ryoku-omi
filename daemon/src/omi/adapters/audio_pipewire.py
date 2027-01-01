"""PipeWire audio capture (real-time Silero neural VAD + pre-roll) and playback/chime adapter."""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import math
import struct
import time
import wave
from collections import deque

import numpy as np

from omi.domain.ports import LevelCallback

log = logging.getLogger(__name__)


def compute_rms_level(pcm_chunk: bytes) -> float:
    """Compute normalized RMS amplitude in [0.0, 1.0] for signed 16-bit LE PCM."""
    usable = len(pcm_chunk) - (len(pcm_chunk) % 2)
    if usable <= 0:
        return 0.0
    count = usable // 2
    samples = struct.unpack(f"<{count}h", pcm_chunk[:usable])
    mean_sq = sum(s * s for s in samples) / count
    rms = math.sqrt(mean_sq) / 32768.0
    return min(1.0, rms * 4.5)


def synthesize_chime_wav(kind: str, *, sample_rate: int = 16000) -> bytes:
    """Generate a subtle, warm in-memory WAV tone cue without external audio files."""
    if kind == "listen":
        notes = [(660.0, 0.055), (880.0, 0.075)]
    elif kind == "ack":
        notes = [(784.0, 0.065)]
    else:
        notes = [(523.25, 0.06)]

    pcm = bytearray()
    for freq, dur in notes:
        total = int(sample_rate * dur)
        fade = max(1, int(sample_rate * 0.012))
        for i in range(total):
            env = 1.0
            if i < fade:
                env = i / fade
            elif i > total - fade:
                env = (total - i) / fade
            val = math.sin(2.0 * math.pi * freq * (i / sample_rate)) * 0.16 * env
            pcm += struct.pack("<h", int(max(-32767, min(32767, val * 32767))))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(pcm))
    return buf.getvalue()


class StreamingSileroVAD:
    """Stateful real-time 16kHz Silero VAD running on 512-sample (32ms) frames."""

    NUM_SAMPLES = 512
    CONTEXT_SAMPLES = 64

    def __init__(self) -> None:
        from faster_whisper.vad import get_vad_model

        self._session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros(self.CONTEXT_SAMPLES, dtype=np.float32)

    def probability(self, pcm_frame: bytes) -> float:
        """Return speech probability in [0.0, 1.0] for one 512-sample s16le frame."""
        samples = np.frombuffer(pcm_frame, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.shape[0] != self.NUM_SAMPLES:
            return 0.0
        inp = np.concatenate([self._context, samples]).reshape(
            1, self.NUM_SAMPLES + self.CONTEXT_SAMPLES
        )
        out, self._h, self._c = self._session.run(
            None,
            {"input": inp, "h": self._h, "c": self._c},
        )
        self._context = samples[-self.CONTEXT_SAMPLES :].copy()
        return float(np.asarray(out).reshape(-1)[0])


class PipeWireAudioCapture:
    """Captures 16kHz mono s16le PCM via pw-record using real-time neural Silero VAD."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        speech_threshold: float = 0.5,
        silence_threshold: float = 0.35,
        silence_duration_s: float = 0.65,
        max_record_s: float = 25.0,
        max_wait_for_speech_s: float = 7.0,
    ) -> None:
        self._sample_rate = sample_rate
        self._speech_threshold = speech_threshold
        self._silence_threshold = silence_threshold
        self._silence_duration_s = silence_duration_s
        self._max_record_s = max_record_s
        self._max_wait_for_speech_s = max_wait_for_speech_s
        self._vad: StreamingSileroVAD | None = None

    def _get_vad(self) -> StreamingSileroVAD:
        if self._vad is None:
            self._vad = StreamingSileroVAD()
        self._vad.reset()
        return self._vad

    async def record_until_silence(
        self,
        *,
        on_level: LevelCallback,
        stop_event: asyncio.Event,
        cancel_event: asyncio.Event,
        max_wait_s: float | None = None,
    ) -> bytes:
        vad = await asyncio.to_thread(self._get_vad)

        proc = await asyncio.create_subprocess_exec(
            "pw-record",
            "--raw",
            "--format=s16",
            f"--rate={self._sample_rate}",
            "--channels=1",
            "-",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert proc.stdout is not None

        # Silero expects exact 512 samples = 1024 bytes (32ms at 16kHz)
        frame_bytes = StreamingSileroVAD.NUM_SAMPLES * 2
        pre_roll: deque[bytes] = deque(maxlen=11)  # ~352ms pre-roll before voice trigger
        captured: list[bytes] = []

        started_at = time.monotonic()
        speech_started_at: float | None = None
        last_speech_at = started_at
        speech_frames = 0
        min_speech_frames = 3  # ~96ms sustained voice filters clicks/pops
        level_tick = 0
        wait_limit = max_wait_s

        try:
            while True:
                if cancel_event.is_set() or stop_event.is_set():
                    break

                now = time.monotonic()
                if speech_started_at is None:
                    if wait_limit is not None and (now - started_at) >= wait_limit:
                        break
                else:
                    if (now - speech_started_at) >= self._max_record_s:
                        break

                try:
                    chunk = await asyncio.wait_for(proc.stdout.readexactly(frame_bytes), timeout=0.15)
                except TimeoutError:
                    continue
                except asyncio.IncompleteReadError:
                    break

                prob = vad.probability(chunk)
                level_tick += 1
                if level_tick % 2 == 0:
                    on_level(compute_rms_level(chunk))

                if speech_started_at is None:
                    pre_roll.append(chunk)
                    if prob >= self._speech_threshold:
                        speech_frames += 1
                        if speech_frames >= min_speech_frames:
                            speech_started_at = time.monotonic()
                            last_speech_at = speech_started_at
                            captured.extend(pre_roll)
                            pre_roll.clear()
                    else:
                        speech_frames = 0
                else:
                    captured.append(chunk)
                    if prob >= self._silence_threshold:
                        last_speech_at = time.monotonic()
                    elif (time.monotonic() - last_speech_at) >= self._silence_duration_s:
                        break
        finally:
            if proc.returncode is None:
                proc.terminate()
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=0.8)
                if proc.returncode is None:
                    proc.kill()
                    with contextlib.suppress(ProcessLookupError):
                        await proc.wait()

        if cancel_event.is_set():
            return b""
        if speech_started_at is None:
            if stop_event.is_set() and pre_roll:
                return b"".join(pre_roll)
            return b""
        return b"".join(captured)


class PipeWireAudioPlayback:
    """Plays WAV bytes and synthetic chimes via pw-play, aborting cleanly on cancel."""

    def __init__(self) -> None:
        self._chimes = {kind: synthesize_chime_wav(kind) for kind in ("listen", "ack", "cancel")}

    async def play_chime(self, kind: str, *, cancel_event: asyncio.Event | None = None) -> None:
        wav = self._chimes.get(kind) or self._chimes["ack"]
        ev = cancel_event or asyncio.Event()
        await self.play_wav(wav, cancel_event=ev)

    async def play_wav(self, wav_bytes: bytes, *, cancel_event: asyncio.Event) -> None:
        if not wav_bytes or cancel_event.is_set():
            return

        proc = await asyncio.create_subprocess_exec(
            "pw-play",
            "-",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert proc.stdin is not None
        stdin = proc.stdin

        async def _feed_and_wait() -> None:
            try:
                stdin.write(wav_bytes)
                await stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                with contextlib.suppress(Exception):
                    stdin.close()
            await proc.wait()

        play_task = asyncio.create_task(_feed_and_wait())
        cancel_task = asyncio.create_task(cancel_event.wait())
        try:
            done, pending = await asyncio.wait(
                {play_task, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

            if cancel_task in done and proc.returncode is None:
                proc.terminate()
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=0.8)
                if proc.returncode is None:
                    proc.kill()
                    with contextlib.suppress(ProcessLookupError):
                        await proc.wait()
        finally:
            if proc.returncode is None:
                proc.terminate()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), timeout=0.5)
