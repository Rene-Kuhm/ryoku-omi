"""Hybrid two-tier BrainPort: Rioplatense Ollama + semantic tool router + Obscura + Gentle Shell."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import urllib.request
from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

from omi.adapters.brain_gentle_shell import GentleShellBrain
from omi.domain.models import SessionInfo
from omi.domain.ports import DeltaCallback, WebBrowserPort
from omi.domain.rioplatense import canonicalize_rioplatense

log = logging.getLogger(__name__)

_EXPLICIT_GS_RE = re.compile(
    r"\b(?:"
    r"(?:dile\s+a|decile\s+a|en|a|usa|usar|abre|abri|manda(?:le)?\s+a|pasa(?:le)?\s+a)\s+gentle\s*shell"
    r"|(?:revisa|revisar|arregla|arreglar|edita|editar|modifica|modificar|crea|crear|implementa|implementar|compila|compilar|ejecuta|ejecutar|corre|correr|commitea|commitear|debuggea|debuggear|instala|instalar|desinstala|desinstalar|descarga|descargar|configura|configurar|automatiza|automatizar|arma|armar|construye|construir|escribe|escribir|genera|generar|organiza|organizar|renombra|renombrar|copia|copiar|mueve|mover|borra|borrar|elimina|eliminar|despliega|desplegar|actualiza|actualizar)\s+(?:el\s+|la\s+|los\s+|las\s+|un\s+|una\s+|mi\s+|mis\s+)?(?:codigo|repositorio|repo|proyecto|archivo|archivos|carpeta|carpetas|test|tests|pruebas|bug|error|build|commit|servidor|script|plugin|daemon|paquete|programa|app|aplicacion|servicio|sistema|documento|informe|reporte|base\s+de\s+datos|contenedor|docker)"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_WEB_RE = re.compile(
    r"\b(?:"
    r"(?:busca|buscar|googlea|averigua|investiga|consulta)\s+(?:en\s+(?:internet|la\s+web|google)\s+)?(?:sobre\s+|que\s+)?"
    r"|(?:entra|entrar|lee|leer|revisa|navega)\s+(?:a\s+|en\s+)?(?:la\s+pagina\s+|el\s+sitio\s+|la\s+web\s+)?(?:https?://)?[a-z0-9.-]+\.[a-z]{2,}"
    r"|(?:noticias\s+(?:de\s+|sobre\s+|hoy)|cuanto\s+(?:esta|vale|cotiza)\s+el\s+dolar|precio\s+del\s+dolar|dolar\s+(?:hoy|blue|oficial)|quien\s+gano)"
    r")\b",
    re.IGNORECASE,
)

_URL_IN_TEXT_RE = re.compile(r"(?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?", re.IGNORECASE)

_PLACEHOLDER_QUERIES = frozenset(
    {"consulta", "consulta breve", "busqueda", "query", "tu consulta", "tema", "..."}
)

_SPANISH_DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_SPANISH_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def should_delegate_to_gentle_shell(prompt: str) -> bool:
    """Fast deterministic check for workspace/coding tasks that belong in Gentle Shell."""
    norm = canonicalize_rioplatense(prompt)
    return bool(_EXPLICIT_GS_RE.search(norm))


def extract_explicit_web_query(prompt: str) -> str | None:
    """Detect explicit internet search / URL read requests for ObscuraWebBrowser."""
    if url_m := _URL_IN_TEXT_RE.search(prompt):
        if re.search(
            r"\b(?:entra|entrar|lee|leé|leer|revisa|revisá|navega|pagina|página|sitio|web|abre|abrí|abrir)\b",
            prompt,
            re.IGNORECASE,
        ):
            return url_m.group(0).rstrip(".,!?;:")
    norm = canonicalize_rioplatense(prompt)
    if not _EXPLICIT_WEB_RE.search(norm):
        return None
    cleaned = re.sub(
        r"^(?:busca|buscar|googlea|averigua|investiga|consulta)\s+(?:en\s+(?:internet|la\s+web|google)\s+)?(?:sobre\s+)?",
        "",
        norm,
    ).strip()
    return cleaned or norm


def _build_fast_system_prompt() -> str:
    now = datetime.now()
    day_name = _SPANISH_DAYS[now.weekday()]
    month_name = _SPANISH_MONTHS[now.month - 1]
    now_str = f"{day_name} {now.day} de {month_name} de {now.year}, {now.hour:02d}:{now.minute:02d}"
    return (
        "Sos Omi, asistente de voz personal en espanol argentino natural (voseo suave, claro y directo; "
        "entendes modismos rioplatenses pero NO abuses de jerga ni muletillas como 'al palo', 'al toque' o 'che'). "
        f"Fecha y hora actual: {now_str}. "
        "SI tenes acceso real y sin limites a: internet (Obscura y fuentes en vivo), navegador interno en Gentle Shell GPUI "
        "(YouTube, sitios web, busqueda), clima en tiempo real, control completo de Ryoku y agentes autonomos en Gentle Shell "
        "capaces de ejecutar comandos, editar archivos, instalar programas y automatizar cualquier tarea en la PC. "
        "NUNCA digas que no tenes acceso ni que no podes hacer algo. "
        "Responde SIEMPRE en 1 o 2 oraciones cortas, claras y utiles, sin markdown ni listas. "
        "Si el usuario pide una accion, responde SOLO con la etiqueta exacta:\n"
        "- Abrir pagina o YouTube en navegador interno de GPUI: [TOOL: open_url https://www.youtube.com] o [TOOL: youtube_search soda stereo]\n"
        "- Controlar Gentle Shell GPUI: [TOOL: gs_new_agent], [TOOL: gs_new_terminal], [TOOL: gs_workspaces], [TOOL: gs_sessions], [TOOL: gs_open_url https://github.com]\n"
        "- Clima: [TOOL: weather today] o [TOOL: weather tomorrow]\n"
        "- Estado o salud de la PC/Ryoku: [TOOL: sysinfo] o [TOOL: doctor]\n"
        "- Controles Ryoku: [TOOL: brightness_down], [TOOL: brightness_up], [TOOL: nightlight_on], [TOOL: nightlight_off], [TOOL: volume_up], [TOOL: volume_down], [TOOL: mute], [TOOL: media_toggle], [TOOL: restart_audio], [TOOL: radio], [TOOL: screenshot], [TOOL: lock]\n"
        "- Buscar noticias, precios o datos actuales en internet: [WEB: dolar blue argentina hoy]\n"
        "- Cualquier otra tarea de accion, codigo, archivos, instalaciones, automatizacion o investigacion compleja: [GS]"
    )


class OllamaFastBrain:
    """Local Ollama streaming chat adapter tuned for <100ms TTFT Rioplatense speech."""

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

    def recent_context_summary(self, max_turns: int = 4) -> str:
        """Return recent conversation turns so delegated Gentle Shell tasks keep context."""
        if not self._history:
            return ""
        recent = list(self._history)[-max_turns:]
        lines = [f"{'Usuario' if m['role'] == 'user' else 'Omi'}: {m['content']}" for m in recent]
        return "\n".join(lines)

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
        """Stream a concise Rioplatense reply.

        Returns (full_text, action_tag) where action_tag is None, 'GS', 'WEB:<q>', or 'TOOL:<name> <arg>'.
        """
        if extra_context:
            sys_content = (
                "Sos Omi, asistente de voz en espanol rioplatense (voseo natural). "
                "Usa los datos web recientes provistos para contestar la pregunta en 1 o 2 oraciones claras y naturales, sin markdown ni URLs."
            )
            user_content = (
                f"Pregunta del usuario: {prompt}\n\nDatos web obtenidos ahora:\n{extra_context}"
            )
        else:
            sys_content = _build_fast_system_prompt()
            user_content = prompt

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
            "options": {"num_predict": 110, "temperature": 0.25},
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

        def _parse_tag(text: str) -> str | None:
            s = text.lstrip()
            if s.startswith("[GS]"):
                return "GS"
            if m := re.match(r"^\[WEB:\s*([^\]]+)\]", s, re.IGNORECASE):
                return f"WEB:{m.group(1).strip()}"
            if m := re.match(r"^\[TOOL:\s*([^\]]+)\]", s, re.IGNORECASE):
                return f"TOOL:{m.group(1).strip()}"
            return None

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
                        if "]" in stripped:
                            checked_prefix = True
                            tag = _parse_tag(stripped)
                            if tag is not None:
                                action_tag = tag
                                break
                            chunks.append(prefix_buf)
                            on_delta(prefix_buf)
                            prefix_buf = ""
                        elif len(stripped) > 100:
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
                tag = _parse_tag(prefix_buf)
                if tag is not None:
                    action_tag = tag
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
    """Two-tier BrainPort: Rioplatense Ollama + semantic tool router + Obscura + Gentle Shell."""

    def __init__(
        self,
        *,
        fast_brain: OllamaFastBrain,
        gentle_shell: GentleShellBrain,
        web_browser: WebBrowserPort | None = None,
        tools_executor: Any = None,
        on_background_reply: Callable[[str], None] | None = None,
    ) -> None:
        self._fast = fast_brain
        self._gs = gentle_shell
        self._web = web_browser
        self._tools = tools_executor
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

        # Tier 1: Ultra-fast local Ollama streaming reply (<100ms TTFT) + semantic tool routing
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
            if action_tag and action_tag.startswith("TOOL:") and self._tools is not None:
                body = action_tag[5:].strip()
                parts = body.split(None, 1)
                if parts:
                    tool_name = parts[0]
                    tool_arg = parts[1] if len(parts) > 1 else ""
                    res = await self._tools.execute_named_tool(tool_name, tool_arg)
                    if res and res.handled:
                        on_delta(res.spoken_reply)
                        return res.spoken_reply
            if action_tag and action_tag.startswith("WEB:") and self._web is not None:
                raw_q = action_tag[4:].strip()
                # Guard against 2B models copying a generic placeholder string.
                clean_q = prompt if raw_q.lower() in _PLACEHOLDER_QUERIES or len(raw_q) < 2 else raw_q
                return await self._answer_with_web(
                    prompt,
                    query=clean_q,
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
        """Open a live autonomous agent tab in Gentle Shell GPUI so Omi has no capability ceiling."""
        ack = "Dale, lo abro y lo ejecuto en Gentle Shell."
        on_delta(ack)

        full_prompt = prompt
        recent_ctx = getattr(self._fast, "recent_context_summary", None)
        if callable(recent_ctx):
            ctx = recent_ctx()
            if ctx and len(prompt.split()) <= 10:
                full_prompt = f"Contexto reciente de la conversacion por voz:\n{ctx}\n\nPedido actual del usuario: {prompt}"

        async def _run_bg() -> None:
            try:
                bg_cancel = asyncio.Event()
                # Open directly as a live visible tab in gentle-shell-gpui unless an explicit RPC session is forced.
                result = await self._gs.ask(
                    full_prompt,
                    session_id=session_id,
                    mode="new_tab",
                    on_delta=lambda _d: None,
                    cancel_event=bg_cancel,
                )
                if (
                    result
                    and self._on_background_reply
                    and not result.startswith("Listo, abri una nueva pestana")
                ):
                    self._on_background_reply(result)
            except Exception as exc:
                log.warning("Background Gentle Shell task failed: %s", exc)

        task = asyncio.create_task(_run_bg())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return ack
