"""Gentle Shell GPUI & gentle-shell-server (Pi JSONL RPC) brain adapter."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import uuid

from omi.domain.models import SessionInfo
from omi.domain.ports import DeltaCallback

log = logging.getLogger(__name__)

_NEW_TAB_INTENT_RE = re.compile(
    r"\b(?:nueva\s+pestana|nueva\s+pestaña|nuevo\s+tab|nueva\s+sesion|nueva\s+sesión|abre\s+una\s+pestaña|abri\s+una\s+pestaña)\b",
    re.IGNORECASE,
)


def extract_delta_from_rpc_record(record: dict) -> tuple[str | None, str | None, bool]:
    """Parse one Pi JSONL RPC record.

    Returns (text_delta, terminal_error, is_done).
    """
    rtype = record.get("type")

    if rtype == "response":
        if record.get("command") == "prompt":
            if not record.get("success", False):
                return None, str(record.get("error") or "Gentle Shell prompt failed"), True
            data = record.get("data") or {}
            if isinstance(data, dict) and data.get("disposition") == "handled":
                return None, None, True
        return None, None, False

    if rtype == "message_update":
        ev = record.get("assistantMessageEvent") or {}
        if isinstance(ev, dict) and ev.get("type") == "text_delta":
            delta = ev.get("delta")
            if isinstance(delta, str):
                return delta, None, False
        return None, None, False

    if rtype == "agent_settled":
        return None, None, True

    return None, None, False


def extract_final_text_from_agent_end(record: dict) -> str:
    """Fallback extraction if an RPC server emits agent_end without text_delta."""
    if record.get("type") != "agent_end":
        return ""
    messages = record.get("messages")
    if not isinstance(messages, list):
        return ""
    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            ]
            joined = "".join(parts).strip()
            if joined:
                return joined
    return ""


class GentleShellBrain:
    """Connects to gentle-shell-server RPC sessions and gentle-shell-gpui."""

    def __init__(
        self,
        *,
        server_bin: str = "gentle-shell-server",
        gpui_bin: str = "gentle-shell-gpui",
        rpc_timeout_s: float = 180.0,
    ) -> None:
        self._server_bin = server_bin
        self._gpui_bin = gpui_bin
        self._rpc_timeout_s = rpc_timeout_s

    async def list_sessions(self) -> list[SessionInfo]:
        proc = await asyncio.create_subprocess_exec(
            self._server_bin,
            "list",
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10.0)
        if proc.returncode != 0:
            raise RuntimeError(stderr.decode("utf-8", errors="replace").strip() or "list failed")

        raw = json.loads(stdout.decode("utf-8") or "[]")
        sessions: list[SessionInfo] = []
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                sessions.append(
                    SessionInfo(
                        id=str(item["id"]),
                        state=str(item.get("state") or "unknown"),
                        title=str(item.get("title") or "Sin titulo"),
                        cwd=str(item.get("cwd") or ""),
                    )
                )
        return sessions

    async def open_new_tab(self, prompt: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            self._gpui_bin,
            "-p",
            prompt,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        # gentle-shell-gpui forwards the prompt to the running window and exits or stays open.
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(proc.wait(), timeout=1.5)
        return "Listo, abri una nueva pestana en Gentle Shell con tu pedido."

    async def ask(
        self,
        prompt: str,
        *,
        session_id: str | None,
        mode: str,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> str:
        if mode == "new_tab" or _NEW_TAB_INTENT_RE.search(prompt):
            return await self.open_new_tab(prompt)

        target_session = session_id
        if not target_session:
            sessions = await self.list_sessions()
            idle = next((s for s in sessions if s.state == "idle"), None)
            if idle or sessions:
                target_session = (idle or sessions[-1]).id
            else:
                return await self.open_new_tab(prompt)

        return await self._ask_via_rpc(
            target_session,
            prompt,
            on_delta=on_delta,
            cancel_event=cancel_event,
        )

    async def _ask_via_rpc(
        self,
        session_id: str,
        prompt: str,
        *,
        on_delta: DeltaCallback,
        cancel_event: asyncio.Event,
    ) -> str:
        proc = await asyncio.create_subprocess_exec(
            self._server_bin,
            "rpc",
            session_id,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert proc.stdin is not None
        assert proc.stdout is not None

        req_id = f"omi-{uuid.uuid4().hex[:10]}"
        cmd = {"id": req_id, "type": "prompt", "message": prompt}
        proc.stdin.write(json.dumps(cmd, ensure_ascii=False).encode("utf-8") + b"\n")
        await proc.stdin.drain()

        chunks: list[str] = []
        fallback_text = ""
        aborted = False

        async def _abort_watcher() -> None:
            nonlocal aborted
            await cancel_event.wait()
            aborted = True
            if proc.returncode is None and proc.stdin is not None:
                with contextlib.suppress(Exception):
                    abort_cmd = {"id": f"abort-{req_id}", "type": "abort"}
                    proc.stdin.write(json.dumps(abort_cmd).encode("utf-8") + b"\n")
                    await proc.stdin.drain()
                    proc.stdin.close()

        watcher = asyncio.create_task(_abort_watcher())
        try:
            deadline = asyncio.get_running_loop().time() + self._rpc_timeout_s
            while not cancel_event.is_set():
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise TimeoutError("Gentle Shell RPC timed out waiting for agent_settled")

                try:
                    raw_line = await asyncio.wait_for(
                        proc.stdout.readline(),
                        timeout=min(remaining, 1.0),
                    )
                except TimeoutError:
                    if proc.returncode is not None:
                        break
                    continue

                if not raw_line:
                    break

                line = raw_line.rstrip(b"\r\n").decode("utf-8", errors="replace").strip()
                if not line:
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    log.debug("Ignoring non-JSON line from gentle-shell-server rpc: %s", line[:120])
                    continue

                if not isinstance(record, dict):
                    continue

                if record.get("type") == "agent_end":
                    end_text = extract_final_text_from_agent_end(record)
                    if end_text:
                        fallback_text = end_text

                delta, err, is_done = extract_delta_from_rpc_record(record)
                if delta:
                    chunks.append(delta)
                    on_delta(delta)
                if err:
                    raise RuntimeError(err)
                if is_done:
                    break
        finally:
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watcher
            with contextlib.suppress(Exception):
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
            if proc.returncode is None:
                with contextlib.suppress(TimeoutError, ProcessLookupError):
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                if proc.returncode is None:
                    proc.terminate()
                    with contextlib.suppress(TimeoutError, ProcessLookupError):
                        await asyncio.wait_for(proc.wait(), timeout=1.0)

        if aborted or cancel_event.is_set():
            return ""
        return ("".join(chunks) or fallback_text).strip()
