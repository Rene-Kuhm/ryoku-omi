"""Unit tests for markdown-to-speech sanitization."""

from omi.domain.speech_text import sanitize_for_speech


def test_strips_markdown_code_and_urls() -> None:
    raw = (
        "## Resultado\n\n"
        "- Revisé [main.py](file:///tmp/main.py) y arreglé `parse_config`.\n"
        "Más info en https://example.com/docs\n\n"
        "```python\nprint('hola')\n```\n"
        "Todo listo."
    )
    out = sanitize_for_speech(raw)
    assert "```" not in out
    assert "https://" not in out
    assert "`" not in out
    assert "main.py" in out
    assert "Todo listo." in out


def test_code_only_reply_returns_spoken_fallback() -> None:
    out = sanitize_for_speech("```bash\nls -la\n```")
    assert out == "Listo, revisa el codigo en pantalla."


def test_truncates_gracefully_at_sentence_boundary() -> None:
    text = "Primera oración completa. " + ("palabra " * 80)
    out = sanitize_for_speech(text, max_chars=80)
    assert len(out) <= 80
    assert out.startswith("Primera oración completa.")
