"""Unit tests for Gentle Shell Pi JSONL RPC parsing."""

from omi.adapters.brain_gentle_shell import (
    extract_delta_from_rpc_record,
    extract_final_text_from_agent_end,
)


def test_extracts_text_delta_and_settled() -> None:
    delta, err, done = extract_delta_from_rpc_record(
        {
            "type": "message_update",
            "assistantMessageEvent": {"type": "text_delta", "delta": "Hola "},
        }
    )
    assert delta == "Hola "
    assert err is None
    assert done is False

    delta, err, done = extract_delta_from_rpc_record({"type": "agent_settled"})
    assert delta is None
    assert err is None
    assert done is True


def test_handles_prompt_failure_and_handled_disposition() -> None:
    delta, err, done = extract_delta_from_rpc_record(
        {
            "type": "response",
            "command": "prompt",
            "success": False,
            "error": "session locked",
        }
    )
    assert delta is None
    assert err == "session locked"
    assert done is True

    delta, err, done = extract_delta_from_rpc_record(
        {
            "type": "response",
            "command": "prompt",
            "success": True,
            "data": {"disposition": "handled"},
        }
    )
    assert delta is None
    assert err is None
    assert done is True


def test_extracts_fallback_from_agent_end() -> None:
    text = extract_final_text_from_agent_end(
        {
            "type": "agent_end",
            "messages": [
                {"role": "user", "content": "hola"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "Respuesta "},
                        {"type": "text", "text": "final."},
                    ],
                },
            ],
        }
    )
    assert text == "Respuesta final."
