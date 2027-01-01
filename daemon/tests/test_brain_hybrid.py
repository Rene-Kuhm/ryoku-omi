"""Unit tests for the two-tier HybridVoiceBrain, web browsing, and noise filter."""

from __future__ import annotations

import asyncio

import pytest

from omi.adapters.brain_hybrid import (
    HybridVoiceBrain,
    extract_explicit_web_query,
    should_delegate_to_gentle_shell,
)
from omi.domain.models import SessionInfo
from omi.domain.policy import is_meaningful_utterance


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hola, ¿me escuchas?", True),
        ("Cambiá al escritorio 2", True),
        ("¡Oh!", False),
        ("Ah.", False),
        ("Hm", False),
        ("a", False),
        ("", False),
    ],
)
def test_noise_filter(text: str, expected: bool) -> None:
    assert is_meaningful_utterance(text) is expected


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Revisá los tests del repositorio", True),
        ("Pasale a Gentle Shell que revise el build", True),
        ("Arreglá el error del plugin", True),
        ("Instalá Docker y configurá el servicio", True),
        ("Creá un script para respaldar mis carpetas", True),
        ("Hola, ¿me escuchas?", False),
        ("Explicame qué es una arquitectura hexagonal", False),
    ],
)
def test_gentle_shell_delegation_classifier(prompt: str, expected: bool) -> None:
    assert should_delegate_to_gentle_shell(prompt) is expected


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Buscá en internet novedades de Arch Linux", "novedades de arch linux"),
        ("¿Cuánto está el dólar hoy?", "cuanto esta el dolar hoy"),
        ("Leé la página es.wikipedia.org/wiki/Rust", "es.wikipedia.org/wiki/Rust"),
        ("Hola, ¿me escuchás?", None),
    ],
)
def test_explicit_web_query_extractor(prompt: str, expected: str | None) -> None:
    got = extract_explicit_web_query(prompt)
    if expected is None:
        assert got is None
    else:
        assert got is not None
        assert expected in got or got == expected


class _StubFastBrain:
    def __init__(self, reply: str = "Sí, te escucho perfecto.", action_tag: str | None = None) -> None:
        self.reply = reply
        self.action_tag = action_tag
        self.calls: list[tuple[str, str | None]] = []

    async def warmup(self) -> None:
        return None

    async def ask_stream(self, prompt: str, *, on_delta, cancel_event, extra_context=None):
        self.calls.append((prompt, extra_context))
        if extra_context is not None:
            ans = f"Resumen web: {extra_context[:30]}"
            on_delta(ans)
            return ans, None
        if self.action_tag is None:
            on_delta(self.reply)
            return self.reply, None
        return "", self.action_tag


class _StubWebBrowser:
    def __init__(self, payload: str = "Dolar blue: venta 1200 pesos.") -> None:
        self.payload = payload
        self.queries: list[str] = []

    async def fetch_url(self, url: str, *, max_chars: int = 2400) -> str:
        self.queries.append(url)
        return self.payload

    async def search(self, query: str, *, max_chars: int = 2000) -> str:
        self.queries.append(query)
        return self.payload


class _StubGSBrain:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None, str]] = []

    async def list_sessions(self) -> list[SessionInfo]:
        return [SessionInfo(id="s1", state="idle", title="Main", cwd="/tmp")]

    async def ask(self, prompt, *, session_id, mode, on_delta, cancel_event) -> str:
        self.calls.append((prompt, session_id, mode))
        await asyncio.sleep(0.02)
        return "Tests corregidos."


async def test_fast_mode_answers_conversation_without_blocking_on_gs() -> None:
    fast = _StubFastBrain("Sí, te escucho claro.")
    gs = _StubGSBrain()
    brain = HybridVoiceBrain(fast_brain=fast, gentle_shell=gs, web_browser=_StubWebBrowser())

    deltas: list[str] = []
    reply = await brain.ask(
        "Hola, ¿me escuchas?",
        session_id="s1",
        mode="fast",
        on_delta=deltas.append,
        cancel_event=asyncio.Event(),
    )

    assert reply == "Sí, te escucho claro."
    assert deltas == ["Sí, te escucho claro."]
    assert gs.calls == []


async def test_fast_mode_delegates_coding_task_asynchronously_and_replies_instantly() -> None:
    fast = _StubFastBrain()
    gs = _StubGSBrain()
    announced: list[str] = []
    brain = HybridVoiceBrain(
        fast_brain=fast,
        gentle_shell=gs,
        web_browser=_StubWebBrowser(),
        on_background_reply=announced.append,
    )

    deltas: list[str] = []
    reply = await brain.ask(
        "Revisá los tests del repositorio",
        session_id="s1",
        mode="fast",
        on_delta=deltas.append,
        cancel_event=asyncio.Event(),
    )

    assert reply == "Dale, lo abro y lo ejecuto en Gentle Shell."
    assert fast.calls == []
    await asyncio.sleep(0.05)
    assert gs.calls == [("Revisá los tests del repositorio", "s1", "new_tab")]
    assert announced == ["Tests corregidos."]


async def test_placeholder_web_query_falls_back_to_user_prompt() -> None:
    fast = _StubFastBrain(action_tag="WEB:consulta breve")
    web = _StubWebBrowser("Resultado real.")
    brain = HybridVoiceBrain(fast_brain=fast, gentle_shell=_StubGSBrain(), web_browser=web)

    await brain.ask(
        "¿Cómo salió el clásico ayer?",
        session_id="s1",
        mode="fast",
        on_delta=lambda _d: None,
        cancel_event=asyncio.Event(),
    )

    assert web.queries == ["¿Cómo salió el clásico ayer?"]


async def test_semantic_tool_tag_executes_allowlisted_tool() -> None:
    class _StubTools:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def execute_named_tool(self, name: str, arg: str = ""):
            from omi.domain.models import ToolResult

            self.calls.append((name, arg))
            return ToolResult(handled=True, spoken_reply="Buscando rock en YouTube.")

    tools = _StubTools()
    fast = _StubFastBrain(action_tag="TOOL:youtube_search rock nacional")
    brain = HybridVoiceBrain(
        fast_brain=fast,
        gentle_shell=_StubGSBrain(),
        web_browser=_StubWebBrowser(),
        tools_executor=tools,
    )

    reply = await brain.ask(
        "Poneme algo de rock nacional",
        session_id="s1",
        mode="fast",
        on_delta=lambda _d: None,
        cancel_event=asyncio.Event(),
    )

    assert tools.calls == [("youtube_search", "rock nacional")]
    assert reply == "Buscando rock en YouTube."


async def test_referential_gentle_shell_delegation_carries_recent_context() -> None:
    fast = _StubFastBrain()
    fast.recent_context_summary = lambda max_turns=4: (
        "Usuario: Necesito mejorar las respuestas\nOmi: Dale."
    )  # type: ignore[attr-defined]
    gs = _StubGSBrain()
    brain = HybridVoiceBrain(fast_brain=fast, gentle_shell=gs, web_browser=_StubWebBrowser())

    reply = await brain.ask(
        "A ver, dile a Gentle Shell.",
        session_id="s1",
        mode="fast",
        on_delta=lambda _d: None,
        cancel_event=asyncio.Event(),
    )

    assert reply == "Dale, lo abro y lo ejecuto en Gentle Shell."
    await asyncio.sleep(0.05)
    assert len(gs.calls) == 1
    assert "Necesito mejorar las respuestas" in gs.calls[0][0]
    assert "A ver, dile a Gentle Shell." in gs.calls[0][0]


async def test_fast_mode_routes_web_search_via_obscura_and_summarizes() -> None:
    fast = _StubFastBrain(action_tag="WEB:dolar hoy argentina")
    web = _StubWebBrowser("Dolar blue: venta 1200 pesos.")
    brain = HybridVoiceBrain(fast_brain=fast, gentle_shell=_StubGSBrain(), web_browser=web)

    reply = await brain.ask(
        "¿Cómo cerró el mercado hoy?",
        session_id="s1",
        mode="fast",
        on_delta=lambda _d: None,
        cancel_event=asyncio.Event(),
    )

    assert web.queries == ["dolar hoy argentina"]
    assert "Dolar blue" in reply
