"""Unit tests for the core OmiOrchestrator state machine."""

from __future__ import annotations

import asyncio
from typing import Any

from omi.domain.models import AssistantState, SessionInfo, ToolResult
from omi.domain.orchestrator import OmiOrchestrator


class FakeSink:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def publish(self, event: dict[str, Any]) -> None:
        self.events.append(event)


class FakeCapture:
    def __init__(self, pcm: bytes = b"\x01\x00" * 1600) -> None:
        self.pcm = pcm

    async def record_until_silence(self, *, on_level, stop_event, cancel_event) -> bytes:
        on_level(0.5)
        await asyncio.sleep(0.01)
        if cancel_event.is_set():
            return b""
        return self.pcm


class FakePlayback:
    def __init__(self) -> None:
        self.played: list[bytes] = []

    async def play_wav(self, wav_bytes: bytes, *, cancel_event) -> None:
        self.played.append(wav_bytes)


class FakeSTT:
    def __init__(self, text: str) -> None:
        self.text = text

    async def transcribe(self, pcm_16k_mono: bytes, *, language: str = "es") -> str:
        return self.text


class FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    async def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return b"RIFFfakewav"


class FakeBrain:
    def __init__(self, reply: str = "Todo listo en Gentle Shell.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str | None, str]] = []

    async def list_sessions(self) -> list[SessionInfo]:
        return [SessionInfo(id="sess-1", state="idle", title="Main", cwd="/tmp")]

    async def ask(self, prompt, *, session_id, mode, on_delta, cancel_event) -> str:
        self.calls.append((prompt, session_id, mode))
        on_delta(self.reply[:10])
        on_delta(self.reply[10:])
        return self.reply


class FakeTools:
    def __init__(self, result: ToolResult | None = None) -> None:
        self.result = result

    async def try_execute(self, utterance: str) -> ToolResult | None:
        return self.result


async def test_voice_turn_routes_to_local_tool_before_brain() -> None:
    sink = FakeSink()
    tts = FakeTTS()
    playback = FakePlayback()
    brain = FakeBrain()
    orch = OmiOrchestrator(
        audio_capture=FakeCapture(),
        audio_playback=playback,
        stt=FakeSTT("Cambiá al workspace 2"),
        tts=tts,
        brain=brain,
        tools=FakeTools(ToolResult(handled=True, spoken_reply="Cambiando al espacio 2.")),
        sink=sink,
    )

    await orch.start_listening()
    assert orch._active_task is not None
    await orch._active_task

    assert orch.snapshot.state == AssistantState.IDLE
    assert brain.calls == []
    assert tts.spoken == ["Cambiando al espacio 2."]
    assert len(playback.played) == 1


async def test_voice_turn_streams_brain_and_speaks_reply() -> None:
    sink = FakeSink()
    tts = FakeTTS()
    playback = FakePlayback()
    brain = FakeBrain("Listo, compiló sin errores.")
    orch = OmiOrchestrator(
        audio_capture=FakeCapture(),
        audio_playback=playback,
        stt=FakeSTT("Revisá los tests del proyecto"),
        tts=tts,
        brain=brain,
        tools=FakeTools(None),
        sink=sink,
    )

    await orch.start_listening()
    assert orch._active_task is not None
    await orch._active_task

    assert orch.snapshot.state == AssistantState.IDLE
    assert orch.snapshot.last_user_text == "Revisá los tests del proyecto"
    assert orch.snapshot.last_assistant_text == "Listo, compiló sin errores."
    assert brain.calls == [("Revisá los tests del proyecto", "sess-1", "rpc")]
    assert tts.spoken == ["Listo, compiló sin errores."]
    assert any(ev.get("type") == "delta" for ev in sink.events)


async def test_send_text_with_speak_disabled_skips_tts() -> None:
    sink = FakeSink()
    tts = FakeTTS()
    playback = FakePlayback()
    brain = FakeBrain("Respuesta silenciosa.")
    orch = OmiOrchestrator(
        audio_capture=FakeCapture(),
        audio_playback=playback,
        stt=FakeSTT(""),
        tts=tts,
        brain=brain,
        tools=FakeTools(None),
        sink=sink,
        speak_replies=False,
    )

    await orch.send_text("Hola Gentle Shell")
    assert orch._active_task is not None
    await orch._active_task

    assert orch.snapshot.last_assistant_text == "Respuesta silenciosa."
    assert tts.spoken == []
    assert playback.played == []
