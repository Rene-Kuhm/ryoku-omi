"""Unit tests for the two-tier HybridVoiceBrain and noise utterance filter."""

from __future__ import annotations

import asyncio

import pytest

from omi.adapters.brain_hybrid import HybridVoiceBrain, should_delegate_to_gentle_shell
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
        ("Hola, ¿me escuchas?", False),
        ("Explicame qué es una arquitectura hexagonal", False),
    ],
)
def test_gentle_shell_delegation_classifier(prompt: str, expected: bool) -> None:
    assert should_delegate_to_gentle_shell(prompt) is expected


class _StubFastBrain:
    def __init__(self, reply: str = "Sí, te escucho perfecto.", wants_gs: bool = False) -> None:
        self.reply = reply
        self.wants_gs = wants_gs
        self.calls: list[str] = []

    async def warmup(self) -> None:
        return None

    async def ask_stream(self, prompt: str, *, on_delta, cancel_event):
        self.calls.append(prompt)
        if not self.wants_gs:
            on_delta(self.reply)
        return ("" if self.wants_gs else self.reply), self.wants_gs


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
    brain = HybridVoiceBrain(fast_brain=fast, gentle_shell=gs)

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

    assert reply == "Listo, se lo paso a Gentle Shell."
    assert fast.calls == []
    await asyncio.sleep(0.05)
    assert gs.calls == [("Revisá los tests del repositorio", "s1", "rpc")]
    assert announced == ["Tests corregidos."]
