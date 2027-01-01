"""Hexagonal ports (protocols) decoupling domain logic from concrete adapters."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from omi.domain.models import SessionInfo, ToolResult

LevelCallback = Callable[[float], None]
DeltaCallback = Callable[[str], None]


class AudioCapturePort(Protocol):
    async def record_until_silence(
        self,
        *,
        on_level: LevelCallback,
        stop_event: asyncio.Event,
        cancel_event: asyncio.Event,
        max_wait_s: float | None = None,
    ) -> bytes:
        """Capture 16kHz mono signed-16-bit PCM audio until VAD silence or stop."""
        ...


class AudioPlaybackPort(Protocol):
    async def play_wav(self, wav_bytes: bytes, *, cancel_event: asyncio.Event) -> None:
        """Play WAV audio bytes; abort promptly if cancel_event is set."""
        ...

    async def play_chime(self, kind: str, *, cancel_event: asyncio.Event | None = None) -> None:
        """Play a short tactile audio cue ('listen', 'ack', 'cancel')."""
        ...


class STTPort(Protocol):
    async def warmup(self) -> None:
        """Pre-load STT model into memory to eliminate cold-start latency."""
        ...

    async def transcribe(self, pcm_16k_mono: bytes, *, language: str = "es") -> str:
        """Convert 16kHz mono PCM int16 bytes into text."""
        ...


class TTSPort(Protocol):
    async def warmup(self) -> None:
        """Pre-load TTS model into memory to eliminate cold-start latency."""
        ...

    async def synthesize(self, text: str) -> bytes:
        """Synthesize spoken text into WAV bytes."""
        ...


class WeatherPort(Protocol):
    async def get_summary(self, *, city: str | None = None, tomorrow: bool = False) -> str:
        """Return a natural Spanish weather summary for local IP or a named city."""
        ...


class WebBrowserPort(Protocol):
    async def fetch_url(self, url: str, *, max_chars: int = 2400) -> str:
        """Render and extract clean text/markdown from a URL via headless browser."""
        ...

    async def search(self, query: str, *, max_chars: int = 2000) -> str:
        """Search live Spanish web/news/reference sources without CAPTCHAs."""
        ...


class BrainPort(Protocol):
    async def list_sessions(self) -> list[SessionInfo]:
        """Return currently available agent sessions."""
        ...

    async def ask(
        self,
        prompt: str,
        *,
        session_id: str | None,
        mode: str,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> str:
        """Send a prompt to the reasoning backend and stream text deltas."""
        ...


class DesktopToolsPort(Protocol):
    async def try_execute(self, utterance: str) -> ToolResult | None:
        """Match and execute a safe local desktop action, or return None."""
        ...


class EventSink(Protocol):
    async def publish(self, event: dict[str, Any]) -> None:
        """Broadcast a structured event to connected UI/CLI clients."""
        ...
