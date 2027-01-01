"""Hybrid two-tier BrainPort: fast local Ollama + Obscura web browsing + Gentle Shell GPUI."""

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
from omi.domain.ports import DeltaCallback, WebBrowserPort

log = logging.getLogger(__name__)

_EXPLICIT_GS_RE = re.compile(
    r"\b(?:"
    r"(?:en|a|usa|usar|abre|abri|manda(?:le)?\s+a|pasa(?:le)?\s+a)\s+gentle\s*shell"
    r"|(?:revisa|revisar|arregla|arreglar|edita|editar|modifica|modificar|crea|crear|implementa|implementar|compila|compilar|ejecuta|ejecutar|corre|correr|commitea|commitear|debuggea|debuggear)\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+)?(?:codigo|repositorio|repo|proyecto|archivo|archivos|test|tests|pruebas|bug|error|build|commit|servidor|script|plugin|daemon)"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_WEB_RE = re.compile(
    r"\b(?:"
    r"(?:busca|buscame|buscar|googlea|averigua|investiga|consulta)\s+(?:en\s+(?:internet|la\s+web|google)\s+)?(?:sobre\s+|que\s+)?"
    r"|(?:entra|entrar|lee|leer|revisa|navega)\s+(?:a\s+|en\s+)?(?:la\s+pagina\s+|el\s+sitio\s+|la\s+web\s+)?(?:https?://)?[a-z0-9.-]+\.[a-z]{2,}"
    r"|(?:noticias\s+(?:de\s+|sobre\s+|hoy)|cuanto\s+(?:esta|vale|cotiza)\s+el\s+dolar|precio\s+del\s+dolar|quien\s+gano)"
    r")\b",
    re.IGNORECASE,
)

_URL_IN_TEXT_RE = re.compile(r"(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?", re.IGNORECASE)

_FAST_SYSTEM_PROMPT = (
    "Eres Omi, asistente de voz ultrarrapido en espanol con acceso completo al sistema Ryoku, "
    "clima en tiempo real, navegacion web con el navegador Obscura y Gentle Shell. "
    "Responde SIEMPRE en 1 o 2 oraciones cortas, naturales y directas, sin markdown, sin listas ni bloques de codigo. "
    "Si el usuario pregunta por hechos actuales, noticias, precios, resultados deportivos o datos de internet que no sabes, "
    "responde SOLO: [WEB: consulta breve]. "
    "Si el usuario pide inspeccionar archivos locales, editar codigo, correr comandos de terminal o usar Gentle Shell, "
    "responde SOLO: [GS]"
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def should_delegate_to_gentle_shell(prompt: str) -> bool:
    """Fast deterministic check for workspace/coding tasks that belong in Gentle Shell."""
    norm = _strip_accents(prompt.lower()).strip()
    return bool(_EXPLICIT_GS_RE.search(norm))


def extract_explicit_web_query(prompt: str) -> str | None:
    """Detect explicit internet search / URL read requests for ObscuraWebBrowser."""
    norm = _strip_accents(prompt.lower()).strip()
    if not _EXPLICIT_WEB_RE.search(norm):
        return None
    if url_m := _URL_IN_TEXT_RE.search(prompt):
        return url_m.group(0).rstrip(".,!?;:")
    cleaned = re.sub(
        r"^(?:busca|buscame|buscar|googlea|averigua|investiga|consulta)\s+(?:en\s+(?:internet|la\s+web|google)\s+)?(?:sobre\s+)?",
        "",
        norm,
    ).strip()
    return cleaned or prompt.strip()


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
        extra_context: str | None = None,
    ) -> tuple[str, str | None]:
        """Stream a concise Spanish reply.

        Returns (full_text, action_tag) where action_tag is None, 'GS', or 'WEB:<query>'.
        """
        now_str = datetime.now().strftime("%H:%M, %Y-%m-%d")
        sys_content = f"{_FAST_SYSTEM_PROMPT} Hora local actual: {now_str}."
        user_content = prompt
        if extra_context:
            sys_content = (
                "Eres Omi, asistente de voz en espanol. Usa los datos web recientes provistos "
                "para responder la pregunta del usuario en 1 o 2 oraciones claras y naturales, sin markdown ni URLs."
            )
            user_content = f"Pregunta del usuario: {prompt}\n\nDatos web obtenidos ahora:\n{extra_context}"

        messages = [
            {"role": "system", "content": sys_content},
            *list(self._history),
            {"role": "user", "content": user_content},
        ]
        payload = {
            "model": self._model,
            "stream": True,
            "think": False,
            "keep_alive": self._keep_alive,
            "messages": messages,
            "options": {"num_predict": 110, "temperature": 0.3},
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
        checked_prefix = extra_context is not None
        action_tag: str | None = None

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
                    if stripped.startswith("["):
                        if stripped.startswith("[GS]"):
                            action_tag = "GS"
                            break
                        if "]" in stripped:
                            checked_prefix = True
                            if m := re.match(r"^\[WEB:\s*([^\]]+)\]", stripped, re.IGNORECASE):
                                action_tag = f"WEB:{m.group(1).strip()}"
                                break
                            chunks.append(prefix_buf)
                            on_delta(prefix_buf)
                            prefix_buf = ""
                        elif len(stripped) > 80:
                            checked_prefix = True
                            chunks.append(prefix_buf)
                            on_delta(prefix_buf)
                            prefix_buf = ""
                        continue
                    checked_prefix = True
                    chunks.append(prefix_buf)
                    on_delta(prefix_buf)
                    prefix_buf = ""
                else:
                    chunks.append(item)
                    on_delta(item)

            if not checked_prefix and prefix_buf:
                stripped = prefix_buf.lstrip()
                if stripped.startswith("[GS]"):
                    action_tag = "GS"
                elif m := re.match(r"^\[WEB:\s*([^\]]+)\]?", stripped, re.IGNORECASE):
                    action_tag = f"WEB:{m.group(1).strip()}"
                else:
                    chunks.append(prefix_buf)
                    on_delta(prefix_buf)
        finally:
            if action_tag is not None or cancel_event.is_set():
                worker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker

        full_text = "".join(chunks).strip()
        if action_tag is None and full_text and not cancel_event.is_set():
            self._history.append({"role": "user", "content": prompt})
            self._history.append({"role": "assistant", "content": full_text})
        return full_text, action_tag


class HybridVoiceBrain:
    """Two-tier BrainPort: instant local Ollama + Obscura web search + async Gentle Shell GPUI."""

    def __init__(
        self,
        *,
        fast_brain: OllamaFastBrain,
        gentle_shell: GentleShellBrain,
        web_browser: WebBrowserPort | None = None,
        on_background_reply: Callable[[str], None] | None = None,
    ) -> None:
        self._fast = fast_brain
        self._gs = gentle_shell
        self._web = web_browser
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

        # Explicit web search / URL fetch via Obscura headless browser
        if self._web is not None:
            web_q = extract_explicit_web_query(prompt)
            if web_q:
                return await self._answer_with_web(
                    prompt,
                    query=web_q,
                    on_delta=on_delta,
                    cancel_event=cancel_event,
                )

        # Tier 1: Ultra-fast local Ollama streaming reply (<100ms TTFT)
        try:
            reply, action_tag = await self._fast.ask_stream(
                prompt,
                on_delta=on_delta,
                cancel_event=cancel_event,
            )
            if cancel_event.is_set():
                return ""
            if action_tag == "GS":
                return self._delegate_async(prompt, session_id=session_id, on_delta=on_delta)
            if action_tag and action_tag.startswith("WEB:") and self._web is not None:
                return await self._answer_with_web(
                    prompt,
                    query=action_tag[4:].strip() or prompt,
                    on_delta=on_delta,
                    cancel_event=cancel_event,
                )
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

    async def _answer_with_web(
        self,
        prompt: str,
        *,
        query: str,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> str:
        assert self._web is not None
        log.info("Searching web via Obscura/feeds for: %r", query)
        context = await self._web.search(query)
        if cancel_event.is_set():
            return ""
        if not context:
            msg = "No encontre informacion actualizada en internet para esa consulta."
            on_delta(msg)
            return msg
        reply, _ = await self._fast.ask_stream(
            prompt,
            on_delta=on_delta,
            cancel_event=cancel_event,
            extra_context=context,
        )
        return reply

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
