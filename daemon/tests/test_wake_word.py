"""Unit tests for Spanish hands-free wake-word extraction."""

import pytest

from omi.domain.wake_word import extract_wake_command


@pytest.mark.parametrize(
    ("utterance", "expected_match", "expected_remainder"),
    [
        ("Omi, cambiá al escritorio 2", True, "cambiá al escritorio 2"),
        ("Oye Omi subí el volumen", True, "subí el volumen"),
        ("¡Hola Omi! Pausá la música", True, "Pausá la música"),
        ("Che Omi, revisá los tests", True, "revisá los tests"),
        ("Omi", True, ""),
        ("Hola Omi.", True, ""),
        ("Hola a mis, cambia el escritorio 2", True, "cambia el escritorio 2"),
        ("A mi me parece que está bien", False, ""),
        ("Hola, ¿cómo andás?", False, ""),
        ("Cambiá al escritorio 2", False, ""),
        ("", False, ""),
    ],
)
def test_wake_word_matching(utterance: str, expected_match: bool, expected_remainder: str) -> None:
    matched, remainder = extract_wake_command(utterance)
    assert matched is expected_match
    assert remainder == expected_remainder
