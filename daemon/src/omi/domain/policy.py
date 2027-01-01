"""Safe Spanish local desktop intent parser and allowlist policy."""

from __future__ import annotations

import re
import unicodedata

from omi.domain.models import DesktopAction

SPANISH_NUMBERS: dict[str, int] = {
    "uno": 1,
    "una": 1,
    "primero": 1,
    "dos": 2,
    "segundo": 2,
    "tres": 3,
    "tercero": 3,
    "cuatro": 4,
    "cuarto": 4,
    "cinco": 5,
    "quinto": 5,
    "seis": 6,
    "sexto": 6,
    "siete": 7,
    "septimo": 7,
    "ocho": 8,
    "octavo": 8,
    "nueve": 9,
    "noveno": 9,
    "diez": 10,
    "decimo": 10,
}

# Explicit allowlist mapping spoken app names -> executable argv[0]
APP_ALLOWLIST: dict[str, tuple[str, str]] = {
    "chrome": ("google-chrome-stable", "Google Chrome"),
    "google chrome": ("google-chrome-stable", "Google Chrome"),
    "navegador": ("google-chrome-stable", "el navegador"),
    "chromium": ("chromium", "Chromium"),
    "firefox": ("firefox", "Firefox"),
    "terminal": ("kitty", "la terminal"),
    "kitty": ("kitty", "Kitty"),
    "alacritty": ("alacritty", "Alacritty"),
    "ghostty": ("ghostty", "Ghostty"),
    "archivos": ("nautilus", "el gestor de archivos"),
    "nautilus": ("nautilus", "Archivos"),
    "obs": ("obs", "OBS"),
    "monitor": ("kitty -e btop", "el monitor del sistema"),
    "btop": ("kitty -e btop", "btop"),
    "gentle shell": ("gentle-shell-gpui", "Gentle Shell"),
    "gentleshell": ("gentle-shell-gpui", "Gentle Shell"),
}

_WORKSPACE_RE = re.compile(
    r"\b(?:cambia|cambiar|pasa|pasar|ir|ve|anda|mover|muevete)\s+(?:(?:al?|el)\s+)?(?:workspace|escritorio|espacio)\s+(\w+)\b"
)
_WORKSPACE_SHORT_RE = re.compile(r"^(?:workspace|escritorio)\s+(\w+)$")
_VOL_SET_RE = re.compile(r"\bvolumen\s+(?:al?\s+|en\s+)?(\d{1,3})\s*(?:por\s*ciento|%)?\b")
_VOL_UP_RE = re.compile(r"\b(?:sube|subi|subir|aumenta|aumentar|mas)\s+(?:el\s+)?volumen\b")
_VOL_DOWN_RE = re.compile(r"\b(?:baja|bajar|reduce|reducir|menos)\s+(?:el\s+)?volumen\b")
_MUTE_ON_RE = re.compile(r"\b(?:silencia|silenciar|mutea|mutear|quita\s+el\s+sonido|sin\s+sonido)\b")
_MUTE_OFF_RE = re.compile(
    r"\b(?:quita\s+el\s+silencio|saca\s+el\s+silencio|desmutea|desmutear|activa\s+el\s+sonido|reactiva\s+el\s+sonido)\b"
)
_FULLSCREEN_RE = re.compile(r"\b(?:pantalla\s+completa|fullscreen)\b")
_CLOSE_WIN_RE = re.compile(r"\b(?:cierra|cerra|cerrar)\s+(?:esta\s+|la\s+)?ventana\b")
_LAUNCH_RE = re.compile(r"^(?:abre|abri|abrir|lanza|lanzar|inicia|iniciar)\s+(.+)$")


def normalize_utterance(text: str) -> str:
    """Lowercase, strip diacritics and trailing punctuation for deterministic matching."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    without_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^\w\s%]", " ", without_accents)
    return re.sub(r"\s+", " ", cleaned).strip()


def _parse_workspace_number(token: str) -> int | None:
    if token.isdigit():
        num = int(token)
        return num if 1 <= num <= 10 else None
    return SPANISH_NUMBERS.get(token)


def parse_desktop_action(utterance: str) -> DesktopAction | None:
    """Match an utterance against the allowlisted local desktop policy.

    Returns None when the utterance should be routed to the AI brain instead.
    """
    norm = normalize_utterance(utterance)
    if not norm:
        return None

    # Do not hijack complex multi-clause prompts intended for the coding agent.
    if len(norm.split()) > 10:
        return None

    if m := (_WORKSPACE_RE.search(norm) or _WORKSPACE_SHORT_RE.match(norm)):
        ws = _parse_workspace_number(m.group(1))
        if ws is not None:
            return DesktopAction(
                kind="workspace",
                argument=str(ws),
                confirmation_text=f"Cambiando al espacio {ws}.",
            )
        return None

    if m := _VOL_SET_RE.search(norm):
        pct = max(0, min(100, int(m.group(1))))
        return DesktopAction(
            kind="volume_set",
            argument=str(pct),
            confirmation_text=f"Volumen ajustado al {pct} por ciento.",
        )

    if _MUTE_OFF_RE.search(norm):
        return DesktopAction(
            kind="mute_set",
            argument="0",
            confirmation_text="Sonido activado.",
        )

    if _MUTE_ON_RE.search(norm):
        return DesktopAction(
            kind="mute_set",
            argument="1",
            confirmation_text="Audio silenciado.",
        )

    if _VOL_UP_RE.search(norm):
        return DesktopAction(
            kind="volume_delta",
            argument="5%+",
            confirmation_text="Subiendo el volumen.",
        )

    if _VOL_DOWN_RE.search(norm):
        return DesktopAction(
            kind="volume_delta",
            argument="5%-",
            confirmation_text="Bajando el volumen.",
        )

    if _FULLSCREEN_RE.search(norm):
        return DesktopAction(
            kind="fullscreen",
            argument="0",
            confirmation_text="Alternando pantalla completa.",
        )

    if _CLOSE_WIN_RE.search(norm):
        return DesktopAction(
            kind="close_window",
            argument="",
            confirmation_text="Cerrando la ventana activa.",
        )

    if m := _LAUNCH_RE.match(norm):
        target = re.sub(r"^(?:el|la|los|las)\s+", "", m.group(1).strip())
        if target in APP_ALLOWLIST:
            command, label = APP_ALLOWLIST[target]
            return DesktopAction(
                kind="launch_app",
                argument=command,
                confirmation_text=f"Abriendo {label}.",
            )

    return None
