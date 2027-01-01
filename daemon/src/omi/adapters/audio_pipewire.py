"""PipeWire audio capture (with energy VAD + RMS meter) and playback adapter."""

from __future__ import annotations

import asyncio
import contextlib
import math
import struct
import time

from omi.domain.ports import LevelCallback


def compute_rms_level(pcm_chunk: bytes) -> float:
    """Compute normalized RMS amplitude in [0.0, 1.0] for signed 16-bit LE PCM."""
    usable = len(pcm_chunk) - (len(pcm_chunk) % 2)
    if usable <= 0:
        return 0.0
    count = usable // 2
    samples = struct.unpack(f"<{count}h", pcm_chunk[:usable])
    mean_sq = sum(s * s for s in samples) / count
    rms = math.sqrt(mean_sq) / 32768.0
    # Boost gentle mic levels visually while clamping to [0, 1]
    return min(1.0, rms * 4.0)


class PipeWireAudioCapture:
    """Captures 16kHz mono s16le PCM via pw-record with automatic silence stop."""

    def __init__(
        self,
        *,
        sample_rate: int = 16000,
        silence_threshold: float = 0.018,
        silence_duration_s: float = 1.4,
        max_record_s: float = 30.0,
        max_wait_for_speech_s: float = 8.0,
    ) -> None:
        self._sample_rate = sample_rate
        self._silence_threshold = silence_threshold
        self._silence_duration_s = silence_duration_s
        self._max_record_s = max_record_s
        self._max_wait_for_speech_s = max_wait_for_speech_s

    async def record_until_silence(
        self,
        *,
        on_level: LevelCallback,
        stop_event: asyncio.Event,
        cancel_event: asyncio.Event,
    ) -> bytes:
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

        # 50ms frame = sample_rate * 2 bytes * 0.05 = 1600 bytes at 16kHz
        chunk_bytes = int(self._sample_rate * 2 * 0.05)
        frames: list[bytes] = []
        started_at = time.monotonic()
        speech_detected = False
        last_voice_at = started_at

        try:
            while True:
                if cancel_event.is_set() or stop_event.is_set():
                    break

                now = time.monotonic()
                elapsed = now - started_at
                if elapsed >= self._max_record_s:
                    break
                if not speech_detected and elapsed >= self._max_wait_for_speech_s:
                    break

                try:
                    chunk = await asyncio.wait_for(proc.stdout.read(chunk_bytes), timeout=0.1)
                except TimeoutError:
                    continue

                if not chunk:
                    break

                frames.append(chunk)
                level = compute_rms_level(chunk)
                on_level(level)

                raw_rms = level / 4.0
                if raw_rms >= self._silence_threshold:
                    speech_detected = True
                    last_voice_at = time.monotonic()
                elif speech_detected and (time.monotonic() - last_voice_at) >= self._silence_duration_s:
                    break
        finally:
            if proc.returncode is None:
                proc.terminate()
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                if proc.returncode is None:
                    proc.kill()
                    with contextlib.suppress(ProcessLookupError):
                        await proc.wait()

        if cancel_event.is_set():
            return b""
        if not speech_detected and not stop_event.is_set():
            return b""
        return b"".join(frames)


class PipeWireAudioPlayback:
    """Plays WAV bytes via pw-play, aborting immediately on cancellation."""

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

        async def _feed_and_wait() -> None:
            try:
                proc.stdin.write(wav_bytes)
                await proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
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
