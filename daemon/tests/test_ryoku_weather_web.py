"""Unit tests for Ryoku system controls, weather intents, sysinfo formatter, and URL normalization."""

import pytest

from omi.adapters.tools_hyprland import build_command_for_action, summarize_ryoku_sysinfo
from omi.adapters.weather_open_meteo import describe_wmo_code
from omi.adapters.web_obscura import normalize_url
from omi.domain.policy import parse_desktop_action


@pytest.mark.parametrize(
    ("utterance", "expected_kind", "expected_arg"),
    [
        ("¿Qué temperatura dan hoy?", "weather", "today|"),
        ("¿Cómo está el clima en Córdoba?", "weather", "today|cordoba"),
        ("¿Va a llover mañana?", "weather", "tomorrow|"),
        ("¿Cómo está la PC?", "ryoku_sysinfo", ""),
        ("¿Cuánta RAM estoy usando?", "ryoku_sysinfo", ""),
        ("Revisá la salud de Ryoku", "ryoku_doctor", ""),
        ("Activá la luz nocturna", "ryoku_nightlight", "on"),
        ("Apagá el filtro azul", "ryoku_nightlight", "off"),
        ("Subí el brillo", "ryoku_brightness", "up"),
        ("Activá el modo juego", "ryoku_gamemode", "start"),
        ("Desactivá el modo juego", "ryoku_gamemode", "stop"),
        ("Activá cafeína", "ryoku_caffeine", "start"),
        ("Prendé el Bluetooth", "ryoku_bluetooth", "on"),
        ("Apagá el Bluetooth", "ryoku_bluetooth", "off"),
        ("Sacá una captura de pantalla", "ryoku_cmd", "ryoku-shell|screenshot"),
        ("Escaneá un QR", "ryoku_cmd", "ryoku-cmd-qr-scan"),
        ("¿Qué canción está sonando?", "ryoku_cmd", "ryoku-cmd-songrec"),
        ("Bloqueá la pantalla", "ryoku_cmd", "ryoku-shell|lock"),
        ("Abrí configuración de Wi-Fi", "ryoku_cmd", "ryoku-shell|hub|open|wifi"),
        ("Abrí ajustes de pantallas", "ryoku_cmd", "ryoku-shell|hub|open|displays"),
        ("Abrí los ajustes de Ryoku", "ryoku_cmd", "ryoku-shell|hub|open"),
        ("Reiniciá el audio", "ryoku_cmd", "ryoku-restart-audio"),
    ],
)
def test_ryoku_and_weather_intents(utterance: str, expected_kind: str, expected_arg: str) -> None:
    action = parse_desktop_action(utterance)
    assert action is not None
    assert action.kind == expected_kind
    assert action.argument == expected_arg
    if expected_kind not in ("weather", "ryoku_sysinfo", "ryoku_doctor"):
        argv = build_command_for_action(action)
        assert argv is not None
        assert argv[0].startswith("ryoku")


def test_summarize_ryoku_sysinfo_formats_spanish() -> None:
    sample = "\n".join(
        [
            "tecnodespegue",
            "ryoku",
            "Arch Linux",
            "x86_64",
            "7.3.11",
            "zsh",
            "i7-14700F",
            "20C / 28T",
            "RX 6600",
            "",
            "8.4G / 32G",
            "26",
            "75G / 1.9T",
            "3",
            "1h 20m",
        ]
    )
    out = summarize_ryoku_sysinfo(sample)
    assert "8.4G / 32G" in out
    assert "26 por ciento" in out
    assert "1h 20m" in out


def test_wmo_and_url_helpers() -> None:
    assert describe_wmo_code(0) == "despejado"
    assert describe_wmo_code(95) == "con tormenta electrica"
    assert normalize_url("es.wikipedia.org/wiki/Rust") == "https://es.wikipedia.org/wiki/Rust"
