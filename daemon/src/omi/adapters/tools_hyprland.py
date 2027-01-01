"""Safe Ryoku, Hyprland, WirePlumber, MPRIS media, and Open-Meteo weather tools adapter."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import urllib.parse
from datetime import datetime

from omi.domain.models import DesktopAction, ToolResult
from omi.domain.policy import parse_desktop_action
from omi.domain.ports import WeatherPort

log = logging.getLogger(__name__)

_SPANISH_DAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_SPANISH_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

# Commands launched detached so interactive/UI Ryoku helpers never block the daemon
_DETACHED_BINARIES = frozenset(
    {
        "ryoku-shell",
        "ryoku-cmd-ryoshot",
        "ryoku-cmd-record",
        "ryoku-cmd-ocr",
        "ryoku-cmd-color-picker",
        "ryoku-cmd-qr-scan",
        "ryoku-cmd-songrec",
        "ryoku-cmd-radio",
        "ryoku-cmd-pin",
        "ryoku-cmd-present",
        "ryoku-cmd-calc",
        "ryoku-app",
        "google-chrome-stable",
        "gentle-shell-gpui",
    }
)

_SAFE_WS_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]{1,40}$")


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
    if action.kind == "open_url":
        parsed = urllib.parse.urlparse(action.argument)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return ["gentle-shell-gpui", "--open-url", action.argument]
    if action.kind == "open_url_chrome":
        parsed = urllib.parse.urlparse(action.argument)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return ["google-chrome-stable", action.argument]
    if action.kind == "gs_new_agent":
        return ["gentle-shell-gpui", "--tab", "a"]
    if action.kind == "gs_new_terminal":
        return ["gentle-shell-gpui", "--tab", "t"]
    if action.kind == "gs_new_agent_prompt":
        return ["gentle-shell-gpui", "-p", action.argument] if action.argument.strip() else None
    if action.kind == "gs_open_url":
        parsed = urllib.parse.urlparse(action.argument)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return ["gentle-shell-gpui", "--open-url", action.argument]
    if action.kind == "gs_create_workspace":
        if not _SAFE_WS_NAME_RE.match(action.argument):
            return None
        return ["gentle-shell-gpui", "workspace", "create", action.argument]
    if action.kind == "gs_switch_workspace":
        if not _SAFE_WS_NAME_RE.match(action.argument):
            return None
        return ["gentle-shell-gpui", "workspace", "switch", action.argument]
    if action.kind == "ryoku_brightness":
        return ["ryoku-cmd-brightness", action.argument]
    if action.kind == "ryoku_nightlight":
        return ["ryoku-cmd-nightlight", action.argument] if action.argument else ["ryoku-cmd-nightlight"]
    if action.kind == "ryoku_gamemode":
        return ["ryoku-cmd-game-mode", action.argument]
    if action.kind == "ryoku_caffeine":
        return ["ryoku-cmd-caffeine", action.argument]
    if action.kind == "ryoku_bluetooth":
        return ["ryoku-bluetooth-power", action.argument]
    if action.kind == "ryoku_cmd":
        parts = [p for p in action.argument.split("|") if p]
        return parts or None
    return None


def summarize_ryoku_sysinfo(raw_stdout: str) -> str:
    """Format ryoku-sysinfo's positional line output into concise spoken Spanish."""
    lines = [line.strip() for line in raw_stdout.splitlines()]
    # Positional format verified from /usr/bin/ryoku-sysinfo:
    # 0=user, 1=host, 2=os, 3=arch, 4=kernel, 5=shell, 6=cpu, 7=cores, 8=gpu, 9=gpu2,
    # 10=ram, 11=ram_pct, 12=disk, 13=disk_pct, 14=uptime
    ram = lines[10] if len(lines) > 10 else ""
    ram_pct = lines[11] if len(lines) > 11 else ""
    disk = lines[12] if len(lines) > 12 else ""
    disk_pct = lines[13] if len(lines) > 13 else ""
    uptime = lines[14] if len(lines) > 14 else ""
    parts = []
    if ram:
        parts.append(
            f"memoria RAM en {ram} ({ram_pct} por ciento)" if ram_pct else f"memoria RAM en {ram}"
        )
    if disk:
        parts.append(f"disco en {disk} ({disk_pct} por ciento)" if disk_pct else f"disco en {disk}")
    if uptime:
        parts.append(f"encendido hace {uptime}")
    if not parts:
        return "El sistema Ryoku esta funcionando normalmente."
    return "Tu sistema tiene " + ", ".join(parts) + "."


class HyprlandDesktopTools:
    """Executes policy-approved Ryoku, Hyprland, PipeWire, playerctl, and weather actions."""

    def __init__(self, *, weather: WeatherPort | None = None) -> None:
        self._weather = weather

    async def execute_named_tool(self, name: str, arg: str = "") -> ToolResult | None:
        """Execute a semantic tool call emitted by the LLM through the strict allowlist."""
        key = name.strip().lower()
        val = arg.strip()
        if key == "weather":
            tomorrow = val.lower().startswith("tomorrow") or val.lower().startswith("manana")
            city = "" if tomorrow or val.lower() in ("", "today", "hoy", "local") else val
            return await self.execute_action(
                DesktopAction(kind="weather", argument=f"{'tomorrow' if tomorrow else 'today'}|{city}")
            )
        if key == "sysinfo":
            return await self.execute_action(DesktopAction(kind="ryoku_sysinfo"))
        if key == "doctor":
            return await self.execute_action(DesktopAction(kind="ryoku_doctor"))
        if key == "gs_new_agent":
            if val:
                return await self.execute_action(
                    DesktopAction(
                        kind="gs_new_agent_prompt",
                        argument=val,
                        confirmation_text="Abriendo un agente nuevo en Gentle Shell.",
                    )
                )
            return await self.execute_action(
                DesktopAction(
                    kind="gs_new_agent",
                    confirmation_text="Abriendo una pestana de agente nueva en Gentle Shell.",
                )
            )
        if key == "gs_new_terminal":
            return await self.execute_action(
                DesktopAction(
                    kind="gs_new_terminal",
                    confirmation_text="Abriendo una terminal nueva en Gentle Shell.",
                )
            )
        if key == "gs_workspaces":
            return await self.execute_action(DesktopAction(kind="gs_workspaces"))
        if key == "gs_sessions":
            return await self.execute_action(DesktopAction(kind="gs_sessions"))
        if key == "gs_open_url" and val:
            url = val if val.startswith(("http://", "https://")) else f"https://{val}"
            return await self.execute_action(
                DesktopAction(
                    kind="gs_open_url",
                    argument=url,
                    confirmation_text="Abriendo la pagina en Gentle Shell.",
                )
            )
        if key == "youtube_search" and val:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(val)
            return await self.execute_action(
                DesktopAction(
                    kind="open_url", argument=url, confirmation_text=f"Buscando {val} en YouTube."
                )
            )
        if key == "open_url" and val:
            url = val if val.startswith(("http://", "https://")) else f"https://{val}"
            return await self.execute_action(
                DesktopAction(
                    kind="open_url",
                    argument=url,
                    confirmation_text="Abriendo la pagina en el navegador.",
                )
            )
        mapping: dict[str, DesktopAction] = {
            "brightness_up": DesktopAction(
                kind="ryoku_brightness", argument="up", confirmation_text="Subiendo el brillo."
            ),
            "brightness_down": DesktopAction(
                kind="ryoku_brightness", argument="down", confirmation_text="Bajando el brillo."
            ),
            "nightlight_on": DesktopAction(
                kind="ryoku_nightlight", argument="on", confirmation_text="Luz nocturna activada."
            ),
            "nightlight_off": DesktopAction(
                kind="ryoku_nightlight", argument="off", confirmation_text="Luz nocturna desactivada."
            ),
            "volume_up": DesktopAction(
                kind="volume_delta", argument="5%+", confirmation_text="Volumen arriba."
            ),
            "volume_down": DesktopAction(
                kind="volume_delta", argument="5%-", confirmation_text="Volumen abajo."
            ),
            "mute": DesktopAction(kind="mute_set", argument="1", confirmation_text="Audio silenciado."),
            "unmute": DesktopAction(kind="mute_set", argument="0", confirmation_text="Sonido activado."),
            "media_toggle": DesktopAction(
                kind="media", argument="play-pause", confirmation_text="Listo."
            ),
            "media_next": DesktopAction(
                kind="media", argument="next", confirmation_text="Siguiente pista."
            ),
            "restart_audio": DesktopAction(
                kind="ryoku_cmd",
                argument="ryoku-restart-audio",
                confirmation_text="Reiniciando el audio.",
            ),
            "gamemode_toggle": DesktopAction(
                kind="ryoku_gamemode", argument="toggle", confirmation_text="Alternando modo juego."
            ),
            "screenshot": DesktopAction(
                kind="ryoku_cmd",
                argument="ryoku-shell|screenshot",
                confirmation_text="Abriendo captura de pantalla.",
            ),
            "lock": DesktopAction(
                kind="ryoku_cmd", argument="ryoku-shell|lock", confirmation_text="Bloqueando pantalla."
            ),
            "radio": DesktopAction(
                kind="ryoku_cmd", argument="ryoku-cmd-radio", confirmation_text="Abriendo la radio."
            ),
        }
        if key in mapping:
            return await self.execute_action(mapping[key])
        return None

    async def try_execute(self, utterance: str) -> ToolResult | None:
        action = parse_desktop_action(utterance)
        if action is None:
            return None
        return await self.execute_action(action)

    async def execute_action(self, action: DesktopAction) -> ToolResult | None:

        if action.kind == "weather" and self._weather is not None:
            when, _, city = action.argument.partition("|")
            summary = await self._weather.get_summary(
                city=city or None,
                tomorrow=(when == "tomorrow"),
            )
            return ToolResult(handled=True, spoken_reply=summary, action_kind="weather", ok=True)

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

        if action.kind == "capabilities":
            return ToolResult(
                handled=True,
                spoken_reply=action.confirmation_text,
                action_kind="capabilities",
                ok=True,
            )

        if action.kind == "ryoku_sysinfo":
            return await self._run_sysinfo()

        if action.kind == "ryoku_doctor":
            return await self._run_doctor()

        if action.kind == "gs_workspaces":
            return await self._run_gs_workspaces()

        if action.kind == "gs_sessions":
            return await self._run_gs_sessions()

        argv = build_command_for_action(action)
        if argv is None:
            return None

        try:
            if argv[0] in _DETACHED_BINARIES:
                await asyncio.create_subprocess_exec(
                    *argv,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                )
                return ToolResult(
                    handled=True,
                    spoken_reply=action.confirmation_text,
                    action_kind=action.kind,
                    ok=True,
                )

            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=6.0)
            if proc.returncode != 0:
                err = stderr.decode("utf-8", errors="replace").strip()
                log.warning("Desktop tool %s failed: %s", argv, err)
                return ToolResult(
                    handled=True,
                    spoken_reply="No pude ejecutar esa accion en Ryoku.",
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

    async def _run_sysinfo(self) -> ToolResult:
        try:
            proc = await asyncio.create_subprocess_exec(
                "ryoku-sysinfo",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=4.0)
            reply = summarize_ryoku_sysinfo(stdout.decode("utf-8", errors="replace"))
            return ToolResult(handled=True, spoken_reply=reply, action_kind="ryoku_sysinfo", ok=True)
        except Exception as exc:
            log.warning("ryoku-sysinfo failed: %s", exc)
            return ToolResult(
                handled=True,
                spoken_reply="No pude leer el estado del sistema.",
                action_kind="ryoku_sysinfo",
                ok=False,
            )

    async def _run_doctor(self) -> ToolResult:
        """Fast (<200ms) live health check of Ryoku services plus sysinfo summary."""
        try:
            services = ["ryoku-shell.service", "ryoku-omi.service", "pipewire.service"]
            proc_svc, proc_sys = await asyncio.gather(
                asyncio.create_subprocess_exec(
                    "systemctl",
                    "--user",
                    "is-active",
                    *services,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                ),
                asyncio.create_subprocess_exec(
                    "ryoku-sysinfo",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                ),
            )
            (svc_out, _), (sys_out, _) = await asyncio.gather(
                asyncio.wait_for(proc_svc.communicate(), timeout=3.0),
                asyncio.wait_for(proc_sys.communicate(), timeout=3.0),
            )
            states = [
                s.strip() for s in svc_out.decode("utf-8", errors="replace").splitlines() if s.strip()
            ]
            down = [
                name.replace(".service", "")
                for name, st in zip(services, states, strict=False)
                if st != "active"
            ]
            sys_summary = summarize_ryoku_sysinfo(sys_out.decode("utf-8", errors="replace"))
            if not down:
                reply = f"Ryoku esta andando perfecto, todos los servicios activos. {sys_summary}"
            else:
                reply = f"Atencion, servicios caidos en Ryoku: {', '.join(down)}. {sys_summary}"
            return ToolResult(
                handled=True, spoken_reply=reply, action_kind="ryoku_doctor", ok=(not down)
            )
        except Exception as exc:
            log.warning("ryoku health check failed: %s", exc)
            return ToolResult(
                handled=True,
                spoken_reply="No pude revisar el estado de Ryoku en este momento.",
                action_kind="ryoku_doctor",
                ok=False,
            )

    async def _run_gs_workspaces(self) -> ToolResult:
        try:
            proc = await asyncio.create_subprocess_exec(
                "gentle-shell-gpui",
                "workspace",
                "list",
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            items = json.loads(stdout.decode("utf-8", errors="replace") or "[]")
            if not items:
                return ToolResult(
                    handled=True,
                    spoken_reply="No hay workspaces activos en Gentle Shell.",
                    action_kind="gs_workspaces",
                    ok=True,
                )
            active = next((w for w in items if w.get("active")), items[0])
            names = ", ".join(str(w.get("name", "?")) for w in items)
            tabs = active.get("tabs", 0)
            reply = f"En Gentle Shell tenes {len(items)} workspace: {names}. El activo es {active.get('name')} con {tabs} pestanas."
            return ToolResult(handled=True, spoken_reply=reply, action_kind="gs_workspaces", ok=True)
        except Exception as exc:
            log.warning("gentle-shell-gpui workspace list failed: %s", exc)
            return ToolResult(
                handled=True,
                spoken_reply="No pude consultar los workspaces de Gentle Shell.",
                action_kind="gs_workspaces",
                ok=False,
            )

    async def _run_gs_sessions(self) -> ToolResult:
        try:
            proc = await asyncio.create_subprocess_exec(
                "gentle-shell-server",
                "list",
                "--json",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            items = json.loads(stdout.decode("utf-8", errors="replace") or "[]")
            if not items:
                return ToolResult(
                    handled=True,
                    spoken_reply="No hay sesiones abiertas en Gentle Shell.",
                    action_kind="gs_sessions",
                    ok=True,
                )
            working = sum(1 for s in items if s.get("state") == "working")
            reply = f"Tenes {len(items)} sesiones en Gentle Shell, {working} trabajando ahora."
            return ToolResult(handled=True, spoken_reply=reply, action_kind="gs_sessions", ok=True)
        except Exception as exc:
            log.warning("gentle-shell-server list failed: %s", exc)
            return ToolResult(
                handled=True,
                spoken_reply="No pude listar las sesiones de Gentle Shell.",
                action_kind="gs_sessions",
                ok=False,
            )
