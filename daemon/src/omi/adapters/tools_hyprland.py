"""Safe Hyprland, WirePlumber, and MPRIS media desktop tools adapter."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from omi.domain.models import DesktopAction, ToolResult
from omi.domain.policy import parse_desktop_action

log = logging.getLogger(__name__)

_SPANISH_DAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_SPANISH_MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def build_command_for_action(action: DesktopAction) -> list[str] | None:
    """Translate a validated DesktopAction into an explicit argv list (shell=False)."""
    if action.kind == "workspace":
        return ["hyprctl", "dispatch", "workspace", action.argument]
    if action.kind == "volume_delta":
        return ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", action.argument]
    if action.kind == "volume_set":
        return ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{action.argument}%"]
    if action.kind == "mute_set":
        return ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", action.argument]
    if action.kind == "mic_mute_set":
        return ["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", action.argument]
    if action.kind == "media":
        return ["playerctl", action.argument]
    if action.kind == "fullscreen":
        return ["hyprctl", "dispatch", "fullscreen", "0"]
    if action.kind == "toggle_floating":
        return ["hyprctl", "dispatch", "togglefloating"]
    if action.kind == "close_window":
        return ["hyprctl", "dispatch", "killactive"]
    if action.kind == "launch_app":
        return ["hyprctl", "dispatch", "exec", action.argument]
    return None


class HyprlandDesktopTools:
    """Executes policy-approved Hyprland, PipeWire, and playerctl actions without a shell."""

    async def try_execute(self, utterance: str) -> ToolResult | None:
        action = parse_desktop_action(utterance)
        if action is None:
            return None

        if action.kind == "time":
            now = datetime.now()
            return ToolResult(
                handled=True,
                spoken_reply=f"Son las {now.hour} y {now.minute:02d}.",
                action_kind="time",
                ok=True,
            )

        if action.kind == "date":
            now = datetime.now()
            day_name = _SPANISH_DAYS[now.weekday()]
            month_name = _SPANISH_MONTHS[now.month - 1]
            return ToolResult(
                handled=True,
                spoken_reply=f"Hoy es {day_name} {now.day} de {month_name}.",
                action_kind="date",
                ok=True,
            )

        argv = build_command_for_action(action)
        if argv is None:
            return None

        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            if proc.returncode != 0:
                err = stderr.decode("utf-8", errors="replace").strip()
                log.warning("Desktop tool %s failed: %s", argv, err)
                return ToolResult(
                    handled=True,
                    spoken_reply="No pude ejecutar esa accion en el escritorio.",
                    action_kind=action.kind,
                    ok=False,
                )
            return ToolResult(
                handled=True,
                spoken_reply=action.confirmation_text,
                action_kind=action.kind,
                ok=True,
            )
        except Exception as exc:
            log.warning("Desktop tool %s raised error: %s", argv, exc)
            return ToolResult(
                handled=True,
                spoken_reply="Hubo un error al ejecutar la accion local.",
                action_kind=action.kind,
                ok=False,
            )
