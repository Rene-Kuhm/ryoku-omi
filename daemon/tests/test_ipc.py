"""Integration tests for the Unix domain socket JSONL IPC server."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from omi.adapters.ipc_server import SocketEventBus, UnixIPCServer
from omi.domain.orchestrator import OmiOrchestrator
from tests.test_orchestrator import (
    FakeBrain,
    FakeCapture,
    FakePlayback,
    FakeSTT,
    FakeTools,
    FakeTTS,
)


async def test_ipc_status_send_and_event_stream(tmp_path: Path) -> None:
    sock_path = tmp_path / "omi.sock"
    bus = SocketEventBus()
    orch = OmiOrchestrator(
        audio_capture=FakeCapture(),
        audio_playback=FakePlayback(),
        stt=FakeSTT(""),
        tts=FakeTTS(),
        brain=FakeBrain("Confirmado por IPC."),
        tools=FakeTools(None),
        sink=bus,
        speak_replies=False,
        hands_free=False,
    )
    server = UnixIPCServer(socket_path=sock_path, orchestrator=orch, bus=bus)
    await server.start()

    try:
        # Subscriber client
        sub_r, sub_w = await asyncio.open_unix_connection(str(sock_path))
        sub_w.write(b'{"cmd":"subscribe"}\n')
        await sub_w.drain()
        first = json.loads((await asyncio.wait_for(sub_r.readline(), timeout=2.0)).decode())
        assert first["type"] == "snapshot"
        assert first["snapshot"]["state"] == "idle"

        # Command client sends a text prompt
        cmd_r, cmd_w = await asyncio.open_unix_connection(str(sock_path))
        cmd_w.write(b'{"cmd":"send","text":"hola"}\n')
        await cmd_w.drain()
        resp = json.loads((await asyncio.wait_for(cmd_r.readline(), timeout=2.0)).decode())
        assert resp["ok"] is True

        seen_assistant = False
        for _ in range(12):
            line = await asyncio.wait_for(sub_r.readline(), timeout=2.0)
            ev = json.loads(line.decode())
            if ev.get("type") == "transcript" and ev.get("role") == "assistant":
                assert ev["text"] == "Confirmado por IPC."
                seen_assistant = True
                break
        assert seen_assistant

        sub_w.close()
        cmd_w.close()
    finally:
        await server.close()
