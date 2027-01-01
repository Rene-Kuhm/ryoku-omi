"""Unit tests for markdown-to-speech sanitization."""

from omi.domain.speech_text import SentenceBuffer, sanitize_for_speech


def test_sentence_buffer_streams_prose_and_skips_split_code_fences() -> None:
    buf = SentenceBuffer(min_chars=10)
    assert buf.push("Primera frase completa. ") == ["Primera frase completa."]
    # Fenced code split across chunks must never be spoken
    assert buf.push("Ahora código: ``") == []
    assert buf.push("`python\nprint('x')\n``") == []
    assert buf.push("`\nY listo el resultado.") == ["Ahora código:"]
    assert buf.flush() == ["Y listo el resultado."]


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
