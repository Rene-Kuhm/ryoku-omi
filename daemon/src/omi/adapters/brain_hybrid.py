"""Hybrid two-tier BrainPort: ultra-fast local Ollama voice + async Gentle Shell GPUI delegation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import unicodedata
import urllib.request
from collections import deque
from datetime import datetime
from typing import Callable

from omi.adapters.brain_gentle_shell import GentleShellBrain
from omi.domain.models import SessionInfo
from omi.domain.ports import DeltaCallback

log = logging.getLogger(__name__)

_EXPLICIT_GS_RE = re.compile(
    r"\b(?:"
    r"(?:en|a|usa|usar|abre|abri|manda(?:le)?\s+a|pasa(?:le)?\s+a)\s+gentle\s*shell"
    r"|(?:revisa|revisar|arregla|arreglar|edita|editar|modifica|modificar|crea|crear|implementa|implementar|compila|compilar|ejecuta|ejecutar|corre|correr|commitea|commitear|debuggea|debuggear)\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+)?(?:codigo|repositorio|repo|proyecto|archivo|archivos|test|tests|pruebas|bug|error|build|commit|servidor|script|plugin|daemon)"
    r")\b",
    re.IGNORECASE,
)

_FAST_SYSTEM_PROMPT = (
    "Eres Omi, asistente de voz ultrarrapido en espanol. "
    "Responde SIEMPRE en 1 o 2 oraciones cortas, naturales y directas, sin markdown, sin listas ni bloques de codigo. "
    "Si el usuario pide inspeccionar archivos, editar codigo, correr comandos, git o usar Gentle Shell, "
    "responde exactamente: [GS]"
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def should_delegate_to_gentle_shell(prompt: str) -> bool:
    """Fast deterministic check for workspace/coding tasks that belong in Gentle Shell."""
    norm = _strip_accents(prompt.lower()).strip()
    return bool(_EXPLICIT_GS_RE.search(norm))


class OllamaFastBrain:
    """Local Ollama streaming chat adapter tuned for <100ms TTFT conversational speech."""

    def __init__(
        self,
        *,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "bolt-fast:latest",
        keep_alive: str = "30m",
        timeout_s: float = 20.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._keep_alive = keep_alive
        self._timeout_s = timeout_s
        self._history: deque[dict[str, str]] = deque(maxlen=8)

    async def warmup(self) -> None:
        """Keep the fast model loaded in Ollama memory so turn 1 hits ~88ms TTFT."""
        def _ping() -> None:
            payload = {
                "model": self._model,
                "messages": [{"role": "user", "content": "ok"}],
                "stream": False,
                "think": False,
                "keep_alive": self._keep_alive,
                "options": {"num_predict": 1},
            }
            req = urllib.request.Request(
                f"{self._base_url}/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=30.0) as resp:
                resp.read()

        try:
            await asyncio.to_thread(_ping)
            log.info("Ollama fast model %s warmed up (keep_alive=%s)", self._model, self._keep_alive)
        except Exception as exc:
            log.warning("Ollama warmup skipped (%s): %s", self._model, exc)

    async def ask_stream(
        self,
        prompt: str,
        *,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> tuple[str, bool]:
        """Stream a concise Spanish reply. Returns (full_text, wants_gentle_shell)."""
        now_str = datetime.now().strftime("%H:%M, %Y-%m-%d")
        messages = [
            {"role": "system", "content": f"{_FAST_SYSTEM_PROMPT} Hora local actual: {now_str}."},
            *list(self._history),
            {"role": "user", "content": prompt},
        ]
        payload = {
            "model": self._model,
            "stream": True,
            "think": False,
            "keep_alive": self._keep_alive,
            "messages": messages,
            "options": {"num_predict": 96, "temperature": 0.35},
        }

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | None | Exception] = asyncio.Queue()

        def _reader() -> None:
            try:
                req = urllib.request.Request(
                    f"{self._base_url}/api/chat",
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=self._timeout_s) as resp:
                    for raw_line in resp:
                        if cancel_event.is_set():
                            break
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        tok = obj.get("message", {}).get("content", "")
                        if tok:
                            loop.call_soon_threadsafe(queue.put_nowait, tok)
                        if obj.get("done"):
                            break
            except Exception as exc:
                loop.call_soon_threadsafe(queue.put_nowait, exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        worker = asyncio.create_task(asyncio.to_thread(_reader))
        chunks: list[str] = []
        prefix_buf = ""
        checked_prefix = False
        wants_gs = False

        try:
            while True:
                if cancel_event.is_set():
                    break
                item = await queue.get()
                if item is None:
                    break
                if isinstance(item, Exception):
                    raise item

                if not checked_prefix:
                    prefix_buf += item
                    stripped = prefix_buf.lstrip()
                    if len(stripped) < 4 and stripped.startswith("["):
                        continue
                    checked_prefix = True
                    if stripped.startswith("[GS]"):
                        wants_gs = True
                        break
                    chunks.append(prefix_buf)
                    on_delta(prefix_buf)
                    prefix_buf = ""
                else:
                    chunks.append(item)
                    on_delta(item)

            if not checked_prefix and prefix_buf:
                if prefix_buf.lstrip().startswith("[GS]"):
                    wants_gs = True
                else:
                    chunks.append(prefix_buf)
                    on_delta(prefix_buf)
        finally:
            if wants_gs or cancel_event.is_set():
                worker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker

        full_text = "".join(chunks).strip()
        if not wants_gs and full_text and not cancel_event.is_set():
            self._history.append({"role": "user", "content": prompt})
            self._history.append({"role": "assistant", "content": full_text})
        return full_text, wants_gs


class HybridVoiceBrain:
    """Two-tier BrainPort: instant local Ollama voice + async Gentle Shell GPUI."""

    def __init__(
        self,
        *,
        fast_brain: OllamaFastBrain,
        gentle_shell: GentleShellBrain,
        on_background_reply: Callable[[str], None] | None = None,
    ) -> None:
        self._fast = fast_brain
        self._gs = gentle_shell
        self._on_background_reply = on_background_reply
        self._bg_tasks: set[asyncio.Task[None]] = set()

    async def warmup(self) -> None:
        await self._fast.warmup()

    async def list_sessions(self) -> list[SessionInfo]:
        return await self._gs.list_sessions()

    async def ask(
        self,
        prompt: str,
        *,
        session_id: str | None,
        mode: str,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> str:
        # Direct Gentle Shell modes when explicitly selected by user
        if mode in ("rpc", "new_tab"):
            return await self._gs.ask(
                prompt,
                session_id=session_id,
                mode=mode,
                on_delta=on_delta,
                cancel_event=cancel_event,
            )

        # Tier 1 -> Tier 2 fast handoff for explicit coding / Gentle Shell orders
        if should_delegate_to_gentle_shell(prompt):
            return self._delegate_async(prompt, session_id=session_id, on_delta=on_delta)

        # Tier 1: Ultra-fast local Ollama streaming reply (<100ms TTFT)
        try:
            reply, wants_gs = await self._fast.ask_stream(
                prompt,
                on_delta=on_delta,
                cancel_event=cancel_event,
            )
            if cancel_event.is_set():
                return ""
            if wants_gs:
                return self._delegate_async(prompt, session_id=session_id, on_delta=on_delta)
            return reply
        except Exception as exc:
            log.warning("Fast Ollama brain unavailable, falling back to Gentle Shell: %s", exc)
            return await self._gs.ask(
                prompt,
                session_id=session_id,
                mode="rpc",
                on_delta=on_delta,
                cancel_event=cancel_event,
            )

    def _delegate_async(
        self,
        prompt: str,
        *,
        session_id: str | None,
        on_delta: DeltaCallback,
    ) -> str:
        """Hand heavy coding work to Gentle Shell in background so voice stays instant."""
        ack = "Listo, se lo paso a Gentle Shell."
        on_delta(ack)

        async def _run_bg() -> None:
            try:
                bg_cancel = asyncio.Event()
                result = await self._gs.ask(
                    prompt,
                    session_id=session_id,
                    mode="new_tab" if not session_id else "rpc",
                    on_delta=lambda _d: None,
                    cancel_event=bg_cancel,
                )
                if result and self._on_background_reply:
                    self._on_background_reply(result)
            except Exception as exc:
                log.warning("Background Gentle Shell task failed: %s", exc)

        task = asyncio.create_task(_run_bg())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return ack
