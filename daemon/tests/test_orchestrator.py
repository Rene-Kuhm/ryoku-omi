"""Unit tests for OmiOrchestrator state machine, streaming TTS, and hands-free mode."""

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
    def __init__(self, pcm_queue: list[bytes] | None = None) -> None:
        self._queue = list(pcm_queue) if pcm_queue is not None else [b"\x01\x00" * 1600]

    async def record_until_silence(
        self, *, on_level, stop_event, cancel_event, max_wait_s=None
    ) -> bytes:
        on_level(0.5)
        await asyncio.sleep(0.01)
        if cancel_event.is_set():
            return b""
        if self._queue:
            return self._queue.pop(0)
        return b""


class FakePlayback:
    def __init__(self) -> None:
        self.played: list[bytes] = []
        self.chimes: list[str] = []

    async def play_wav(self, wav_bytes: bytes, *, cancel_event) -> None:
        self.played.append(wav_bytes)

    async def play_chime(self, kind: str, *, cancel_event=None) -> None:
        self.chimes.append(kind)


class FakeSTT:
    def __init__(self, text: str | list[str]) -> None:
        self._texts = [text] if isinstance(text, str) else list(text)
        self.warmed = False

    async def warmup(self) -> None:
        self.warmed = True

    async def transcribe(self, pcm_16k_mono: bytes, *, language: str = "es") -> str:
        if self._texts:
            return self._texts.pop(0)
        return ""


class FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.warmed = False

    async def warmup(self) -> None:
        self.warmed = True

    async def synthesize(self, text: str) -> bytes:
        self.spoken.append(text)
        return b"RIFFfakewav"


class FakeBrain:
    def __init__(self, reply: str = "Todo listo en Gentle Shell.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str | None, str]] = []
        self.first_sentence_spoken_mid_stream = False

    async def list_sessions(self) -> list[SessionInfo]:
        return [SessionInfo(id="sess-1", state="idle", title="Main", cwd="/tmp")]

    async def ask(self, prompt, *, session_id, mode, on_delta, cancel_event) -> str:
        self.calls.append((prompt, session_id, mode))
        on_delta(self.reply[:10])
        on_delta(self.reply[10:])
        return self.reply


class SlowStreamingBrain(FakeBrain):
    """Emits first sentence, pauses briefly to verify TTS already started speaking before completion."""

    def __init__(self, tts: FakeTTS) -> None:
        super().__init__("Primera oracion lista para hablar. Segunda oracion al final.")
        self._tts = tts

    async def ask(self, prompt, *, session_id, mode, on_delta, cancel_event) -> str:
        self.calls.append((prompt, session_id, mode))
        on_delta("Primera oracion lista para hablar. ")
        await asyncio.sleep(0.05)
        self.first_sentence_spoken_mid_stream = len(self._tts.spoken) >= 1
        on_delta("Segunda oracion al final.")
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
        tools=FakeTools(ToolResult(handled=True, spoken_reply="Espacio 2.")),
        sink=sink,
        hands_free=False,
    )

    await orch.start_listening()
    assert orch._active_task is not None
    await orch._active_task

    assert orch.snapshot.state == AssistantState.IDLE
    assert brain.calls == []
    assert tts.spoken == ["Espacio 2."]
    assert len(playback.played) == 1
    assert "listen" in playback.chimes


async def test_streaming_tts_starts_speaking_before_brain_finishes() -> None:
    sink = FakeSink()
    tts = FakeTTS()
    playback = FakePlayback()
    brain = SlowStreamingBrain(tts)
    orch = OmiOrchestrator(
        audio_capture=FakeCapture(),
        audio_playback=playback,
        stt=FakeSTT("Revisá los tests del proyecto"),
        tts=tts,
        brain=brain,
        tools=FakeTools(None),
        sink=sink,
        hands_free=False,
    )

    await orch.warmup()
    assert orch.snapshot.ready is True

    await orch.start_listening()
    assert orch._active_task is not None
    await orch._active_task

    assert brain.first_sentence_spoken_mid_stream is True
    assert orch.snapshot.state == AssistantState.IDLE
    assert tts.spoken == [
        "Primera oracion lista para hablar.",
        "Segunda oracion al final.",
    ]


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
        hands_free=False,
    )

    await orch.send_text("Hola Gentle Shell")
    assert orch._active_task is not None
    await orch._active_task

    assert orch.snapshot.last_assistant_text == "Respuesta silenciosa."
    assert tts.spoken == []
    assert playback.played == []


async def test_hands_free_standby_executes_one_breath_wake_command() -> None:
    sink = FakeSink()
    tts = FakeTTS()
    playback = FakePlayback()
    brain = FakeBrain()
    # First utterance is ignored (no wake word); second starts with "Omi," and runs local tool
    capture = FakeCapture([b"\x01\x00" * 1600, b"\x01\x00" * 1600])
    stt = FakeSTT(["Conversacion normal de fondo", "Omi, subí el volumen"])
    orch = OmiOrchestrator(
        audio_capture=capture,
        audio_playback=playback,
        stt=stt,
        tts=tts,
        brain=brain,
        tools=FakeTools(ToolResult(handled=True, spoken_reply="Volumen arriba.")),
        sink=sink,
        hands_free=True,
        follow_up_s=0.0,
    )

    await orch.start_background_standby()
    for _ in range(40):
        if tts.spoken:
            break
        await asyncio.sleep(0.02)
    await orch.shutdown()

    assert tts.spoken == ["Volumen arriba."]
    assert "ack" in playback.chimes
    assert brain.calls == []
