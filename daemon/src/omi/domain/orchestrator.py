"""Core voice assistant state machine, streaming TTS, and hands-free wake-word orchestrator."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any

from omi.domain.models import AssistantState, DaemonSnapshot, TranscriptEntry
from omi.domain.policy import is_meaningful_utterance
from omi.domain.ports import (
    AudioCapturePort,
    AudioPlaybackPort,
    BrainPort,
    DesktopToolsPort,
    EventSink,
    STTPort,
    TTSPort,
)
from omi.domain.speech_text import SentenceBuffer, sanitize_for_speech
from omi.domain.wake_word import extract_wake_command

log = logging.getLogger(__name__)


class OmiOrchestrator:
    """Coordinates hands-free wake word, active listening, STT, local tools, brain RPC, and streaming TTS."""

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
        brain_mode: str = "fast",
        session_id: str | None = None,
        speak_replies: bool = True,
        hands_free: bool = True,
        follow_up_s: float = 5.0,
    ) -> None:
        self._capture = audio_capture
        self._playback = audio_playback
        self._stt = stt
        self._tts = tts
        self._brain = brain
        self._tools = tools
        self._sink = sink
        self._language = language
        self._follow_up_s = max(0.0, follow_up_s)

        self.snapshot = DaemonSnapshot(
            brain_mode=brain_mode,
            selected_session_id=session_id,
            speak_replies=speak_replies,
            hands_free=hands_free,
        )
        self._active_task: asyncio.Task[None] | None = None
        self._standby_task: asyncio.Task[None] | None = None
        self._standby_cancel = asyncio.Event()
        self._stop_listen_event = asyncio.Event()
        self._cancel_event = asyncio.Event()
        self._mic_lock = asyncio.Lock()
        self._lock = asyncio.Lock()
        self._shutdown = False

    def get_snapshot(self) -> dict[str, Any]:
        return self.snapshot.to_dict()

    async def warmup(self) -> None:
        """Pre-load STT, TTS, and fast Brain models into memory in parallel."""
        try:
            tasks = [self._stt.warmup(), self._tts.warmup()]
            brain_warmup = getattr(self._brain, "warmup", None)
            if callable(brain_warmup):
                tasks.append(brain_warmup())
            await asyncio.gather(*tasks)
            self.snapshot.ready = True
            await self._publish_snapshot()
            log.info("Omi models warmed up and ready")
        except Exception as exc:
            log.warning("Warmup failed (will retry lazily): %s", exc)

    async def start_background_standby(self) -> None:
        if not self.snapshot.hands_free or self._shutdown:
            return
        if self._standby_task and not self._standby_task.done():
            return
        self._standby_cancel = asyncio.Event()
        self._standby_task = asyncio.create_task(self._standby_loop())

    async def stop_background_standby(self) -> None:
        self._standby_cancel.set()
        if self._standby_task and not self._standby_task.done():
            self._standby_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._standby_task
        self._standby_task = None

    async def shutdown(self) -> None:
        self._shutdown = True
        await self.stop_background_standby()
        await self.cancel()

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
        if mode not in ("fast", "rpc", "new_tab"):
            raise ValueError(f"Unsupported brain mode: {mode}")
        self.snapshot.brain_mode = mode
        await self._publish_snapshot()
        return self.get_snapshot()

    async def set_speak_replies(self, enabled: bool) -> dict[str, Any]:
        self.snapshot.speak_replies = bool(enabled)
        await self._publish_snapshot()
        return self.get_snapshot()

    async def set_hands_free(self, enabled: bool) -> dict[str, Any]:
        self.snapshot.hands_free = bool(enabled)
        if self.snapshot.hands_free:
            await self.start_background_standby()
        else:
            await self.stop_background_standby()
        await self._publish_snapshot()
        return self.get_snapshot()

    async def set_voice(self, voice: str) -> dict[str, Any]:
        setter = getattr(self._tts, "set_voice", None)
        if callable(setter) and voice:
            setter(voice)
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

    async def start_listening(self, *, play_cue: bool = True) -> dict[str, Any]:
        async with self._lock:
            await self._pause_standby_locked()
            if self._active_task and not self._active_task.done():
                await self._cancel_locked()
            self._stop_listen_event = asyncio.Event()
            self._cancel_event = asyncio.Event()
            self._active_task = asyncio.create_task(self._run_voice_turn(play_cue=play_cue))
        return self.get_snapshot()

    async def stop_listening(self) -> dict[str, Any]:
        self._stop_listen_event.set()
        return self.get_snapshot()

    async def cancel(self) -> dict[str, Any]:
        async with self._lock:
            await self._cancel_locked()
        self.snapshot.follow_up_active = False
        await self._set_state(AssistantState.IDLE, error_message="")
        if self.snapshot.hands_free and not self._shutdown:
            await self.start_background_standby()
        return self.get_snapshot()

    async def send_text(self, text: str) -> dict[str, Any]:
        prompt = text.strip()
        if not prompt:
            return self.get_snapshot()
        async with self._lock:
            await self._pause_standby_locked()
            if self._active_task and not self._active_task.done():
                await self._cancel_locked()
            self._stop_listen_event = asyncio.Event()
            self._cancel_event = asyncio.Event()
            self._active_task = asyncio.create_task(self._run_text_turn(prompt, source="text"))
        return self.get_snapshot()

    async def _pause_standby_locked(self) -> None:
        self._standby_cancel.set()
        if self._standby_task and not self._standby_task.done():
            self._standby_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._standby_task
        self._standby_task = None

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
        self.snapshot.follow_up_active = False

    async def _standby_loop(self) -> None:
        """Continuously listens at low CPU via Silero VAD for 'Omi, <order>'."""
        log.info("Hands-free wake-word standby active (say 'Omi, ...')")
        while self.snapshot.hands_free and not self._shutdown and not self._standby_cancel.is_set():
            if self.snapshot.state != AssistantState.IDLE:
                await asyncio.sleep(0.15)
                continue

            stop_ev = asyncio.Event()
            try:
                async with self._mic_lock:
                    if self._standby_cancel.is_set() or self.snapshot.state != AssistantState.IDLE:
                        continue
                    pcm = await self._capture.record_until_silence(
                        on_level=lambda _lvl: None,
                        stop_event=stop_ev,
                        cancel_event=self._standby_cancel,
                        max_wait_s=None,
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Standby mic capture error (retrying): %s", exc)
                await asyncio.sleep(1.0)
                continue

            if self._standby_cancel.is_set() or not pcm:
                continue

            try:
                text = (await self._stt.transcribe(pcm, language=self._language)).strip()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Standby STT error: %s", exc)
                continue

            if not text:
                continue

            matched, remainder = extract_wake_command(text)
            log.info("Standby heard: %r -> wake=%s remainder=%r", text, matched, remainder)
            if not matched:
                continue
            self._cancel_event = asyncio.Event()
            self._stop_listen_event = asyncio.Event()

            if remainder:
                await self._playback.play_chime("ack", cancel_event=self._cancel_event)
                await self._process_utterance(remainder, source="wake")
                await self._run_follow_up_window()
            else:
                await self._run_voice_turn(play_cue=True, resume_standby=False)

    async def _run_voice_turn(self, *, play_cue: bool = True, resume_standby: bool = True) -> None:
        try:
            self.snapshot.follow_up_active = False
            await self._set_state(AssistantState.LISTENING, error_message="", partial_reply="")
            if play_cue:
                await self._playback.play_chime("listen", cancel_event=self._cancel_event)

            pcm = await self._capture_active_pcm(max_wait_s=None)
            self.snapshot.level = 0.0

            if self._cancel_event.is_set() or not pcm:
                await self._set_state(AssistantState.IDLE)
                return

            await self._set_state(AssistantState.TRANSCRIBING)
            text = (await self._stt.transcribe(pcm, language=self._language)).strip()
            log.info("Active heard: %r", text)
            if self._cancel_event.is_set() or not is_meaningful_utterance(text):
                await self._set_state(AssistantState.IDLE)
                return

            # Strip optional wake prefix if user said "Omi, ..." even after pressing hotkey.
            matched, remainder = extract_wake_command(text)
            utterance = remainder if (matched and remainder) else text
            if not is_meaningful_utterance(utterance):
                await self._set_state(AssistantState.IDLE)
                return

            await self._process_utterance(utterance, source="voice")
            if not self._cancel_event.is_set():
                await self._run_follow_up_window()
        except asyncio.CancelledError:
            self.snapshot.level = 0.0
            self.snapshot.follow_up_active = False
            await self._set_state(AssistantState.IDLE)
            raise
        except Exception as exc:
            log.exception("Voice turn failed")
            self.snapshot.level = 0.0
            self.snapshot.follow_up_active = False
            await self._set_state(AssistantState.ERROR, error_message=str(exc))
        finally:
            if resume_standby and self.snapshot.hands_free and not self._shutdown:
                await self.start_background_standby()

    async def _run_follow_up_window(self) -> None:
        """Keep listening briefly after a reply so the user can continue without repeating 'Omi'."""
        if self._follow_up_s <= 0 or self._cancel_event.is_set() or not self.snapshot.hands_free:
            return

        while not self._cancel_event.is_set() and self.snapshot.hands_free and not self._shutdown:
            # Brief echo-settle pause so speaker tail never feeds back into the mic
            await asyncio.sleep(0.28)
            if self._cancel_event.is_set():
                return
            self.snapshot.follow_up_active = True
            self._stop_listen_event = asyncio.Event()
            await self._set_state(AssistantState.LISTENING, partial_reply="")

            pcm = await self._capture_active_pcm(max_wait_s=self._follow_up_s)
            self.snapshot.level = 0.0
            self.snapshot.follow_up_active = False

            if self._cancel_event.is_set() or not pcm:
                await self._set_state(AssistantState.IDLE)
                return

            await self._set_state(AssistantState.TRANSCRIBING)
            text = (await self._stt.transcribe(pcm, language=self._language)).strip()
            log.info("Follow-up heard: %r", text)
            if self._cancel_event.is_set() or not is_meaningful_utterance(text):
                await self._set_state(AssistantState.IDLE)
                return

            matched, remainder = extract_wake_command(text)
            utterance = remainder if (matched and remainder) else text
            if not is_meaningful_utterance(utterance):
                await self._set_state(AssistantState.IDLE)
                return
            await self._process_utterance(utterance, source="voice")

    async def _capture_active_pcm(self, *, max_wait_s: float | None) -> bytes:
        loop = asyncio.get_running_loop()

        def on_level(level: float) -> None:
            clamped = max(0.0, min(1.0, float(level)))
            self.snapshot.level = clamped
            loop.create_task(self._sink.publish({"type": "level", "level": round(clamped, 4)}))

        async with self._mic_lock:
            return await self._capture.record_until_silence(
                on_level=on_level,
                stop_event=self._stop_listen_event,
                cancel_event=self._cancel_event,
                max_wait_s=max_wait_s,
            )

    async def _run_text_turn(self, text: str, *, source: str) -> None:
        try:
            await self._process_utterance(text, source=source)
        except asyncio.CancelledError:
            await self._set_state(AssistantState.IDLE)
            raise
        except Exception as exc:
            log.exception("Text turn failed")
            await self._set_state(AssistantState.ERROR, error_message=str(exc))
        finally:
            if self.snapshot.hands_free and not self._shutdown:
                await self.start_background_standby()

    async def _process_utterance(self, text: str, *, source: str) -> None:
        self.snapshot.last_user_text = text
        self.snapshot.partial_reply = ""
        self._append_history(TranscriptEntry(role="user", text=text, source=source))
        await self._sink.publish({"type": "transcript", "role": "user", "text": text, "source": source})

        # 1. Fast local desktop intent router (executes immediately, zero LLM round-trip)
        tool_result = await self._tools.try_execute(text)
        if tool_result and tool_result.handled:
            reply = tool_result.spoken_reply
            self.snapshot.last_assistant_text = reply
            self._append_history(TranscriptEntry(role="assistant", text=reply, source="tool"))
            await self._sink.publish(
                {"type": "transcript", "role": "assistant", "text": reply, "source": "tool"}
            )
            await self._speak_single(reply)
            await self._set_state(AssistantState.IDLE)
            return

        # 2. Gentle Shell GPUI / Server brain with real-time sentence-streaming TTS
        await self._set_state(AssistantState.THINKING, partial_reply="")
        if not self.snapshot.selected_session_id:
            await self.refresh_sessions()

        chunks: list[str] = []
        sentence_buf = SentenceBuffer()
        tts_queue: asyncio.Queue[str | None] = asyncio.Queue()
        spoke_any = False
        loop = asyncio.get_running_loop()

        async def _speech_worker() -> None:
            nonlocal spoke_any
            while True:
                sentence = await tts_queue.get()
                if sentence is None or self._cancel_event.is_set():
                    break
                try:
                    wav = await self._tts.synthesize(sentence)
                    if wav and not self._cancel_event.is_set():
                        if not spoke_any:
                            spoke_any = True
                            await self._set_state(AssistantState.SPEAKING)
                        await self._playback.play_wav(wav, cancel_event=self._cancel_event)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log.warning("Streaming TTS failed for sentence: %s", exc)

        speech_task: asyncio.Task[None] | None = None
        if self.snapshot.speak_replies:
            speech_task = asyncio.create_task(_speech_worker())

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
            if speech_task is not None and not self._cancel_event.is_set():
                for sentence in sentence_buf.push(delta):
                    tts_queue.put_nowait(sentence)

        try:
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

                if speech_task is not None:
                    # If the brain returned a non-streamed reply (e.g. open_new_tab), push it now.
                    if not chunks:
                        for sentence in sentence_buf.push(final_reply):
                            tts_queue.put_nowait(sentence)
                    for tail in sentence_buf.flush():
                        tts_queue.put_nowait(tail)
                    tts_queue.put_nowait(None)
                    await speech_task
                    speech_task = None
        finally:
            if speech_task is not None:
                tts_queue.put_nowait(None)
                if self._cancel_event.is_set():
                    speech_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await speech_task

        await self._set_state(AssistantState.IDLE, partial_reply="")

    async def _speak_single(self, text: str) -> None:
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
