"""Unit tests for the safe Spanish desktop intent policy."""

import pytest

from omi.adapters.tools_hyprland import build_command_for_action
from omi.domain.policy import parse_desktop_action


@pytest.mark.parametrize(
    ("utterance", "expected_kind", "expected_arg"),
    [
        ("Cambiá al workspace 3", "workspace", "3"),
        ("Hola, cambia el escritorio 2", "workspace", "2"),
        ("Siguiente escritorio", "workspace", "e+1"),
        ("Escritorio anterior", "workspace", "e-1"),
        ("ir al escritorio dos", "workspace", "2"),
        ("workspace 10", "workspace", "10"),
        ("Subí el volumen", "volume_delta", "5%+"),
        ("Bajá el volumen", "volume_delta", "5%-"),
        ("Volumen al 65 por ciento", "volume_set", "65"),
        ("Volumen al 150%", "volume_set", "100"),
        ("Silenciá el audio", "mute_set", "1"),
        ("Quitá el silencio", "mute_set", "0"),
        ("Silenciá el micrófono", "mic_mute_set", "1"),
        ("Activá el micrófono", "mic_mute_set", "0"),
        ("Pausá la música", "media", "play-pause"),
        ("Siguiente canción", "media", "next"),
        ("Canción anterior", "media", "previous"),
        ("Pantalla completa", "fullscreen", "0"),
        ("Ventana flotante", "toggle_floating", ""),
        ("Cerrá esta ventana", "close_window", ""),
        ("Abrí Firefox", "launch_app", "firefox"),
        ("Abre Gentle Shell", "launch_app", "gentle-shell-gpui"),
        ("Abrí la terminal", "launch_app", "kitty"),
    ],
)
def test_allowlisted_spanish_intents(utterance: str, expected_kind: str, expected_arg: str) -> None:
    action = parse_desktop_action(utterance)
    assert action is not None
    assert action.kind == expected_kind
    assert action.argument == expected_arg
    argv = build_command_for_action(action)
    assert argv is not None
    assert len(argv) >= 2


@pytest.mark.parametrize(
    "utterance",
    [
        "Cambiá al workspace 99",
        "Abrí rm -rf /",
        "Abrí bash -c whoami",
        "Explicame cómo funciona la arquitectura hexagonal en este repositorio por favor",
        "Revisá el archivo config.json y cambiá el puerto del servidor local",
        "",
    ],
)
def test_rejects_unsafe_or_brain_utterances(utterance: str) -> None:
    assert parse_desktop_action(utterance) is None
