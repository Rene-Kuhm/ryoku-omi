"""Unit tests for the Rioplatense Spanish NLU knowledge base, ASR repair, and intent mapping."""

import pytest

from omi.adapters.brain_hybrid import extract_explicit_web_query
from omi.adapters.tools_hyprland import build_command_for_action
from omi.domain.policy import parse_desktop_action
from omi.domain.rioplatense import (
    canonicalize_rioplatense,
    load_rioplatense_kb,
    repair_asr_rioplatense,
)
from omi.domain.wake_word import extract_wake_command


def test_rioplatense_kb_loads_hotwords_and_glossary() -> None:
    kb = load_rioplatense_kb()
    assert "YouTube" in kb.whisper_hotwords
    assert "Omi" in kb.whisper_hotwords
    assert "compu" in kb.glossary_prompt()


@pytest.mark.parametrize(
    ("raw", "expected_contains"),
    [
        ("Puedes abrir Show2 y buscarme un tema musical.", "youtube"),
        ("¿Qué día soy?", "que dia es hoy"),
        ("Fijate si va a shover mañana", "llover"),
        ("Che boludo, abrime el Guasap", "whatsapp"),
    ],
)
def test_asr_phonetic_repair_and_canonicalization(raw: str, expected_contains: str) -> None:
    repaired = repair_asr_rioplatense(raw)
    canon = canonicalize_rioplatense(repaired)
    assert expected_contains in canon


@pytest.mark.parametrize(
    ("utterance", "expected_kind", "expected_arg_sub"),
    [
        (
            "Puedes abrir Show2 y buscarme un tema musical.",
            "open_url",
            "youtube.com/results?search_query=musica",
        ),
        ("Ok. Puedes abrir ShowTube.", "open_url", "https://www.youtube.com"),
        ("¿Puedes abrirse a YouTube?", "open_url", "https://www.youtube.com"),
        ("Ok. ¿Puedes abrir una gente nuevo en Gente del Ciel?", "gs_new_agent", ""),
        ("Abre una gente.", "gs_new_agent", ""),
        ("Sí, abrimuevo, asient.", "gs_new_agent", ""),
        (
            "Abrí un agente nuevo en Gentle Shell para revisar el build",
            "gs_new_agent_prompt",
            "revisar el build",
        ),
        ("Abrí una terminal nueva en Gentle Shell", "gs_new_terminal", ""),
        ("¿Qué workspaces tengo en Gentle Shell?", "gs_workspaces", ""),
        ("Creá un workspace demo en Gentle Shell", "gs_create_workspace", "demo"),
        ("Cambiá al workspace demo en Gentle Shell", "gs_switch_workspace", "demo"),
        ("¿Qué sesiones tengo en Gentle Shell?", "gs_sessions", ""),
        ("Abrí GitHub en Gentle Shell", "gs_open_url", "https://github.com"),
        ("Ok, revisa el sistema Ryoku si está funcionando bien.", "ryoku_doctor", ""),
        ("No puedes navegar por Internet.", "capabilities", ""),
        ("¿Tienes acceso a internet?", "capabilities", ""),
        ("¿Qué temperatura se doy?", "weather", "today|"),
        (
            "Che, poneme Soda Stereo en YouTube",
            "open_url",
            "youtube.com/results?search_query=soda+stereo",
        ),
        ("Abrime YouTube porfa", "open_url", "https://www.youtube.com"),
        ("Abrime YouTube en Chrome", "open_url_chrome", "https://www.youtube.com"),
        ("Abrime Spotify", "open_url", "https://open.spotify.com"),
        ("¿Qué día soy?", "date", ""),
        ("Che, fijate si va a caer agua mañana", "weather", "tomorrow|"),
        ("Me mata el brillo un toque", "ryoku_brightness", "down"),
        ("Che, poneme la luz cálida", "ryoku_nightlight", "on"),
        ("Se tildó el audio, arreglalo", "ryoku_cmd", "ryoku-restart-audio"),
        ("Decime cómo está la compu", "ryoku_sysinfo", ""),
        ("Bajame el volumen un cachito", "volume_delta", "5%-"),
        ("Subime el volumen al palo", "volume_set", "100"),
    ],
)
def test_rioplatense_end_to_end_intents(
    utterance: str, expected_kind: str, expected_arg_sub: str
) -> None:
    action = parse_desktop_action(utterance)
    assert action is not None, f"Expected action for {utterance!r}"
    assert action.kind == expected_kind
    assert expected_arg_sub in action.argument
    if expected_kind == "open_url":
        argv = build_command_for_action(action)
        assert argv is not None
        assert argv[:2] == ["gentle-shell-gpui", "--open-url"]
    elif expected_kind == "open_url_chrome":
        argv = build_command_for_action(action)
        assert argv is not None
        assert argv[0] == "google-chrome-stable"
    elif expected_kind in (
        "gs_new_agent",
        "gs_new_terminal",
        "gs_new_agent_prompt",
        "gs_open_url",
        "gs_create_workspace",
        "gs_switch_workspace",
    ):
        argv = build_command_for_action(action)
        assert argv is not None
        assert argv[0] == "gentle-shell-gpui"


def test_rioplatense_web_idiom_for_dolar() -> None:
    q = extract_explicit_web_query("Che, tirame cuánto está el verde hoy")
    assert q is not None
    assert "dolar" in q


def test_soy_omi_does_not_false_trigger_wake() -> None:
    matched, rem = extract_wake_command("Soy Omi.")
    assert matched is False
    assert rem == ""
