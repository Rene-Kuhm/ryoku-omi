"""Local Unix domain socket JSONL IPC server and event broadcaster."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path
from typing import Any

from omi.domain.orchestrator import OmiOrchestrator

log = logging.getLogger(__name__)


class SocketEventBus:
    """Thread/async-safe broadcast hub for subscribed Unix socket clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.StreamWriter] = set()

    def add(self, writer: asyncio.StreamWriter) -> None:
        self._subscribers.add(writer)

    def remove(self, writer: asyncio.StreamWriter) -> None:
        self._subscribers.discard(writer)

    async def publish(self, event: dict[str, Any]) -> None:
        if not self._subscribers:
            return
        encoded = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
        dead: list[asyncio.StreamWriter] = []
        for writer in list(self._subscribers):
            try:
                writer.write(encoded)
                await writer.drain()
            except Exception:
                dead.append(writer)
        for writer in dead:
            self._subscribers.discard(writer)
            with contextlib.suppress(Exception):
                writer.close()


class UnixIPCServer:
    """JSONL command + event server over an owner-only Unix domain socket."""

    def __init__(
        self,
        *,
        socket_path: Path,
        orchestrator: OmiOrchestrator,
        bus: SocketEventBus,
    ) -> None:
        self._socket_path = socket_path
        self._orchestrator = orchestrator
        self._bus = bus
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        self._socket_path.parent.mkdir(parents=True, exist_ok=True)
        if self._socket_path.exists():
            self._socket_path.unlink()
        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(self._socket_path),
        )
        os.chmod(self._socket_path, 0o600)
        log.info("Omi IPC listening on %s", self._socket_path)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self._socket_path.exists():
            with contextlib.suppress(OSError):
                self._socket_path.unlink()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        subscribed = False
        try:
            while raw_line := await reader.readline():
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except json.JSONDecodeError as exc:
                    await self._write(writer, {"ok": False, "error": f"invalid json: {exc}"})
                    continue

                if not isinstance(req, dict):
                    await self._write(writer, {"ok": False, "error": "request must be a JSON object"})
                    continue

                cmd = str(req.get("cmd") or "").strip()
                if cmd == "subscribe":
                    subscribed = True
                    self._bus.add(writer)
                    await self._write(
                        writer,
                        {"type": "snapshot", "snapshot": self._orchestrator.get_snapshot()},
                    )
                    # Refresh sessions asynchronously so UI sees live Gentle Shell tabs
                    asyncio.create_task(self._orchestrator.refresh_sessions())
                    continue

                response = await self._dispatch(cmd, req)
                await self._write(writer, response)
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            if subscribed:
                self._bus.remove(writer)
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    async def _dispatch(self, cmd: str, req: dict[str, Any]) -> dict[str, Any]:
        try:
            if cmd == "status":
                return {"ok": True, "snapshot": self._orchestrator.get_snapshot()}
            if cmd == "toggle":
                return {"ok": True, "snapshot": await self._orchestrator.toggle_listening()}
            if cmd == "listen":
                return {"ok": True, "snapshot": await self._orchestrator.start_listening()}
            if cmd == "stop":
                return {"ok": True, "snapshot": await self._orchestrator.stop_listening()}
            if cmd == "cancel":
                return {"ok": True, "snapshot": await self._orchestrator.cancel()}
            if cmd == "send":
                text = str(req.get("text") or "")
                return {"ok": True, "snapshot": await self._orchestrator.send_text(text)}
            if cmd == "sessions":
                sessions = await self._orchestrator.refresh_sessions()
                return {
                    "ok": True,
                    "sessions": sessions,
                    "snapshot": self._orchestrator.get_snapshot(),
                }
            if cmd == "set_session":
                sid = req.get("session_id")
                snap = await self._orchestrator.set_session(str(sid) if sid else None)
                return {"ok": True, "snapshot": snap}
            if cmd == "set_mode":
                mode = str(req.get("mode") or "")
                snap = await self._orchestrator.set_mode(mode)
                return {"ok": True, "snapshot": snap}
            if cmd == "set_speak":
                enabled = bool(req.get("enabled", True))
                snap = await self._orchestrator.set_speak_replies(enabled)
                return {"ok": True, "snapshot": snap}
            if cmd == "set_hands_free":
                enabled = bool(req.get("enabled", True))
                snap = await self._orchestrator.set_hands_free(enabled)
                return {"ok": True, "snapshot": snap}
            if cmd == "set_voice":
                voice = str(req.get("voice") or "").strip()
                snap = await self._orchestrator.set_voice(voice)
                return {"ok": True, "snapshot": snap}
            return {"ok": False, "error": f"unknown command: {cmd}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    @staticmethod
    async def _write(writer: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
        writer.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        await writer.drain()
