"""Core voice assistant state machine and turn orchestrator."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from omi.domain.models import AssistantState, DaemonSnapshot, TranscriptEntry
from omi.domain.ports import (
    AudioCapturePort,
    AudioPlaybackPort,
    BrainPort,
    DesktopToolsPort,
    EventSink,
    STTPort,
    TTSPort,
)
from omi.domain.speech_text import sanitize_for_speech

log = logging.getLogger(__name__)


class OmiOrchestrator:
    """Coordinates listening, STT, local tool routing, brain RPC, and TTS."""

    def __init__(
        self,
        *,
        audio_capture: AudioCapturePort,
        audio_playback: AudioPlaybackPort,
        stt: STTPort,
        tts: TTSPort,
        brain: BrainPort,
        tools: DesktopToolsPort,
        sink: EventSink,
        language: str = "es",
        brain_mode: str = "rpc",
        session_id: str | None = None,
        speak_replies: bool = True,
    ) -> None:
        self._capture = audio_capture
        self._playback = audio_playback
        self._stt = stt
        self._tts = tts
        self._brain = brain
        self._tools = tools
        self._sink = sink
        self._language = language

        self.snapshot = DaemonSnapshot(
            brain_mode=brain_mode,
            selected_session_id=session_id,
            speak_replies=speak_replies,
        )
        self._active_task: asyncio.Task[None] | None = None
        self._stop_listen_event = asyncio.Event()
        self._cancel_event = asyncio.Event()
        self._lock = asyncio.Lock()

    def get_snapshot(self) -> dict[str, Any]:
        return self.snapshot.to_dict()

    async def refresh_sessions(self) -> list[dict[str, Any]]:
        try:
            sessions = await self._brain.list_sessions()
        except Exception as exc:
            log.warning("Failed to list Gentle Shell sessions: %s", exc)
            sessions = []
        self.snapshot.sessions = sessions
        if self.snapshot.selected_session_id and not any(
            s.id == self.snapshot.selected_session_id for s in sessions
        ):
            self.snapshot.selected_session_id = None
        if not self.snapshot.selected_session_id and sessions:
            idle = next((s for s in sessions if s.state == "idle"), None)
            self.snapshot.selected_session_id = (idle or sessions[-1]).id
        payload = [s.to_dict() for s in sessions]
        await self._sink.publish(
            {
                "type": "sessions",
                "sessions": payload,
                "selected_session_id": self.snapshot.selected_session_id,
            }
        )
        return payload

    async def set_session(self, session_id: str | None) -> dict[str, Any]:
        self.snapshot.selected_session_id = session_id or None
        await self._publish_snapshot()
        return self.get_snapshot()

    async def set_mode(self, mode: str) -> dict[str, Any]:
        if mode not in ("rpc", "new_tab"):
            raise ValueError(f"Unsupported brain mode: {mode}")
        self.snapshot.brain_mode = mode
        await self._publish_snapshot()
        return self.get_snapshot()

    async def set_speak_replies(self, enabled: bool) -> dict[str, Any]:
        self.snapshot.speak_replies = bool(enabled)
        await self._publish_snapshot()
        return self.get_snapshot()

    async def toggle_listening(self) -> dict[str, Any]:
        state = self.snapshot.state
        if state in (AssistantState.IDLE, AssistantState.ERROR):
            await self.start_listening()
        elif state == AssistantState.LISTENING:
            await self.stop_listening()
        else:
            await self.cancel()
        return self.get_snapshot()

    async def start_listening(self) -> dict[str, Any]:
        async with self._lock:
            if self._active_task and not self._active_task.done():
                await self._cancel_locked()
            self._stop_listen_event = asyncio.Event()
            self._cancel_event = asyncio.Event()
            self._active_task = asyncio.create_task(self._run_voice_turn())
        return self.get_snapshot()

    async def stop_listening(self) -> dict[str, Any]:
        self._stop_listen_event.set()
        return self.get_snapshot()

    async def cancel(self) -> dict[str, Any]:
        async with self._lock:
            await self._cancel_locked()
        await self._set_state(AssistantState.IDLE, error_message="")
        return self.get_snapshot()

    async def send_text(self, text: str) -> dict[str, Any]:
        prompt = text.strip()
        if not prompt:
            return self.get_snapshot()
        async with self._lock:
            if self._active_task and not self._active_task.done():
                await self._cancel_locked()
            self._stop_listen_event = asyncio.Event()
            self._cancel_event = asyncio.Event()
            self._active_task = asyncio.create_task(self._run_text_turn(prompt, source="text"))
        return self.get_snapshot()

    async def _cancel_locked(self) -> None:
        self._cancel_event.set()
        self._stop_listen_event.set()
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._active_task
        self._active_task = None
        self.snapshot.level = 0.0
        self.snapshot.partial_reply = ""

    async def _run_voice_turn(self) -> None:
        try:
            await self._set_state(AssistantState.LISTENING, error_message="", partial_reply="")
            loop = asyncio.get_running_loop()

            def on_level(level: float) -> None:
                clamped = max(0.0, min(1.0, float(level)))
                self.snapshot.level = clamped
                loop.create_task(self._sink.publish({"type": "level", "level": round(clamped, 4)}))

            pcm = await self._capture.record_until_silence(
                on_level=on_level,
                stop_event=self._stop_listen_event,
                cancel_event=self._cancel_event,
            )
            self.snapshot.level = 0.0

            if self._cancel_event.is_set():
                await self._set_state(AssistantState.IDLE)
                return

            if not pcm:
                await self._set_state(AssistantState.IDLE)
                return

            await self._set_state(AssistantState.TRANSCRIBING)
            text = (await self._stt.transcribe(pcm, language=self._language)).strip()
            if self._cancel_event.is_set() or not text:
                await self._set_state(AssistantState.IDLE)
                return

            await self._process_utterance(text, source="voice")
        except asyncio.CancelledError:
            self.snapshot.level = 0.0
            await self._set_state(AssistantState.IDLE)
            raise
        except Exception as exc:
            log.exception("Voice turn failed")
            self.snapshot.level = 0.0
            await self._set_state(AssistantState.ERROR, error_message=str(exc))

    async def _run_text_turn(self, text: str, *, source: str) -> None:
        try:
            await self._process_utterance(text, source=source)
        except asyncio.CancelledError:
            await self._set_state(AssistantState.IDLE)
            raise
        except Exception as exc:
            log.exception("Text turn failed")
            await self._set_state(AssistantState.ERROR, error_message=str(exc))

    async def _process_utterance(self, text: str, *, source: str) -> None:
        self.snapshot.last_user_text = text
        self.snapshot.partial_reply = ""
        self._append_history(TranscriptEntry(role="user", text=text, source=source))
        await self._sink.publish({"type": "transcript", "role": "user", "text": text, "source": source})

        tool_result = await self._tools.try_execute(text)
        if tool_result and tool_result.handled:
            reply = tool_result.spoken_reply
            self.snapshot.last_assistant_text = reply
            self._append_history(TranscriptEntry(role="assistant", text=reply, source="tool"))
            await self._sink.publish(
                {"type": "transcript", "role": "assistant", "text": reply, "source": "tool"}
            )
            await self._speak_if_enabled(reply)
            await self._set_state(AssistantState.IDLE)
            return

        await self._set_state(AssistantState.THINKING, partial_reply="")
        await self.refresh_sessions()

        chunks: list[str] = []
        loop = asyncio.get_running_loop()

        def on_delta(delta: str) -> None:
            if not delta:
                return
            chunks.append(delta)
            self.snapshot.partial_reply = "".join(chunks)
            loop.create_task(
                self._sink.publish(
                    {
                        "type": "delta",
                        "delta": delta,
                        "text": self.snapshot.partial_reply,
                    }
                )
            )

        reply = await self._brain.ask(
            text,
            session_id=self.snapshot.selected_session_id,
            mode=self.snapshot.brain_mode,
            on_delta=on_delta,
            cancel_event=self._cancel_event,
        )

        if self._cancel_event.is_set():
            await self._set_state(AssistantState.IDLE, partial_reply="")
            return

        final_reply = (reply or "".join(chunks)).strip()
        if final_reply:
            self.snapshot.last_assistant_text = final_reply
            self.snapshot.partial_reply = ""
            self._append_history(TranscriptEntry(role="assistant", text=final_reply, source="brain"))
            await self._sink.publish(
                {"type": "transcript", "role": "assistant", "text": final_reply, "source": "brain"}
            )
            await self._speak_if_enabled(final_reply)

        await self._set_state(AssistantState.IDLE, partial_reply="")

    async def _speak_if_enabled(self, text: str) -> None:
        if not self.snapshot.speak_replies or self._cancel_event.is_set():
            return
        spoken = sanitize_for_speech(text)
        if not spoken:
            return
        await self._set_state(AssistantState.SPEAKING)
        wav = await self._tts.synthesize(spoken)
        if wav and not self._cancel_event.is_set():
            await self._playback.play_wav(wav, cancel_event=self._cancel_event)

    def _append_history(self, entry: TranscriptEntry) -> None:
        self.snapshot.history.append(entry)
        if len(self.snapshot.history) > 20:
            self.snapshot.history = self.snapshot.history[-20:]

    async def _set_state(
        self,
        state: AssistantState,
        *,
        error_message: str | None = None,
        partial_reply: str | None = None,
    ) -> None:
        self.snapshot.state = state
        if error_message is not None:
            self.snapshot.error_message = error_message
        if partial_reply is not None:
            self.snapshot.partial_reply = partial_reply
        await self._publish_snapshot()

    async def _publish_snapshot(self) -> None:
        await self._sink.publish({"type": "snapshot", "snapshot": self.snapshot.to_dict()})
