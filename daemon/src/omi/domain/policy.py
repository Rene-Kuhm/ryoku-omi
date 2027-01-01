"""Safe Spanish (Rioplatense-aware) local desktop, Ryoku system, web shortcut, and weather policy."""

from __future__ import annotations

import re
import urllib.parse

from omi.domain.models import DesktopAction
from omi.domain.rioplatense import (
    canonicalize_rioplatense,
    load_rioplatense_kb,
    strip_accents_lower,
)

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

# Explicit allowlist mapping spoken app names -> executable command string (executed with shell=False)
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
    "notas": ("ryoku-app notes", "Notas"),
    "calculadora": ("ryoku-cmd-calc", "la calculadora"),
    "gentle shell": ("gentle-shell-gpui", "Gentle Shell"),
    "gentleshell": ("gentle-shell-gpui", "Gentle Shell"),
}

# Allowlisted Ryoku Hub sections (ryoku-shell hub open <section>)
RYOKU_HUB_SECTIONS: dict[str, tuple[str, str]] = {
    "widgets": ("widgets", "los widgets"),
    "pantallas": ("displays", "las pantallas"),
    "monitores": ("displays", "los monitores"),
    "wifi": ("wifi", "la configuracion de Wi-Fi"),
    "wi fi": ("wifi", "la configuracion de Wi-Fi"),
    "bluetooth": ("bluetooth", "la configuracion de Bluetooth"),
    "atajos": ("shortcuts", "los atajos de teclado"),
    "teclado": ("keyboard", "la configuracion de teclado"),
    "barra": ("bar", "la configuracion de la barra"),
    "notificaciones": ("notifications", "las notificaciones"),
    "sonidos": ("sounds", "los sonidos"),
    "sonido": ("sounds", "los sonidos"),
    "portapapeles": ("clipboard", "el portapapeles"),
    "animaciones": ("animations", "las animaciones"),
    "telefono": ("phone", "la conexion de telefono"),
    "celular": ("phone", "la conexion de telefono"),
}

_POLITE_PREFIX_RE = re.compile(
    r"^(?:puedes|me\s+puedes|podrias|me\s+podrias|quiero\s+que|necesito\s+que|te\s+pido\s+que)\s+"
)

# Gentle Shell GPUI direct control intents
_GS_NEW_AGENT_PROMPT_RE = re.compile(
    r"\b(?:abre|abrir|crea|crear|inicia|iniciar|pon|poner)\s+(?:un\s+)?(?:nuevo\s+)?(?:agente|pestana\s+de\s+agente|tab\s+de\s+agente)(?:\s+nuevo)?(?:\s+en\s+gentle\s*shell)?\s+(?:para|con|que)\s+(.+)$"
)
_GS_NEW_AGENT_RE = re.compile(
    r"\b(?:(?:abre|abrir|crea|crear|inicia|iniciar|pon|poner)\s+(?:un\s+)?(?:nuevo\s+)?(?:agente|pestana\s+de\s+agente|tab\s+de\s+agente)(?:\s+nuevo)?(?:\s+en\s+gentle\s*shell)?|nuevo\s+agente(?:\s+en\s+gentle\s*shell)?)\b"
)
_GS_NEW_TERMINAL_RE = re.compile(
    r"\b(?:(?:abre|abrir|crea|crear|pon|poner)\s+(?:una\s+)?(?:nueva\s+)?(?:terminal|pestana\s+de\s+terminal|tab\s+de\s+terminal)(?:\s+nueva)?\s+en\s+gentle\s*shell|nueva\s+terminal\s+en\s+gentle\s*shell)\b"
)
_GS_WORKSPACES_RE = re.compile(
    r"\b(?:(?:que|cuales|lista|listar|muestra|mostrar)\s+(?:los\s+)?workspaces?\s+(?:tengo\s+)?(?:en|de)\s+gentle\s*shell|en\s+que\s+workspace\s+estoy\s+en\s+gentle\s*shell)\b"
)
_GS_CREATE_WS_RE = re.compile(
    r"\b(?:crea|crear)\s+(?:un\s+)?workspace\s+(?:llamado\s+)?([\w.-]+)\s+en\s+gentle\s*shell\b"
)
_GS_SWITCH_WS_RE = re.compile(
    r"\b(?:cambia|cambiar|pasa|pasar|ir)\s+(?:al?\s+)?workspace\s+([\w.-]+)\s+en\s+gentle\s*shell\b"
)
_GS_SESSIONS_RE = re.compile(
    r"\b(?:(?:que|cuales|lista|listar|muestra|mostrar)\s+(?:las\s+|los\s+)?(?:sesiones|agentes)\s+(?:tengo\s+)?(?:abiertos?|abiertas?|activos?|activas?)?\s*(?:en|de)?\s*gentle\s*shell|que\s+agentes\s+tengo\s+abiertos)\b"
)
_GS_OPEN_SITE_RE = re.compile(r"\b(?:abre|abrir)\s+(.+?)\s+en\s+gentle\s*shell\b")

# YouTube & browser search intents (Rioplatense-friendly: "puedes abrir youtube y busca...", "pon X en youtube")
_YOUTUBE_AND_SEARCH_RE = re.compile(
    r"\b(?:abre|abrir|pon|poner|entra\s+a)\s+youtube\s+(?:y\s+)?(?:busca|buscar|pon|poner|reproduce|reproducir)\s+(.+)$"
)
_IN_YOUTUBE_RE = re.compile(
    r"\b(?:pon|poner|busca|buscar|reproduce|reproducir|escucha|escuchar)\s+(.+?)\s+en\s+youtube\b"
)
_GOOGLE_BROWSER_SEARCH_RE = re.compile(
    r"\b(?:abre|abrir)\s+(?:google|chrome|el\s+navegador)\s+(?:y\s+)?(?:busca|buscar)\s+(.+)$"
)

_WORKSPACE_NEXT_RE = re.compile(
    r"\b(?:siguiente|proximo)\s+(?:workspace|escritorio|espacio)\b|\b(?:workspace|escritorio|espacio)\s+(?:siguiente|proximo)\b"
)
_WORKSPACE_PREV_RE = re.compile(
    r"\b(?:anterior)\s+(?:workspace|escritorio|espacio)\b|\b(?:workspace|escritorio|espacio)\s+(?:anterior)\b"
)
_WORKSPACE_RE = re.compile(
    r"\b(?:cambia|cambiar|pasa|pasar|ir|ve|anda|mover|muevete|pon|pone|poner)\s+(?:(?:al?|el)\s+)?(?:workspace|escritorio|espacio)\s+(\w+)\b"
)
_WORKSPACE_SHORT_RE = re.compile(r"^(?:workspace|escritorio|espacio)\s+(\w+)$")

_VOL_SET_RE = re.compile(r"\bvolumen\s+(?:al?\s+|en\s+)?(\d{1,3})\s*(?:por\s*ciento|%)?\b")
_VOL_UP_RE = re.compile(r"\b(?:sube|subi|subir|aumenta|aumentar|mas)\s+(?:el\s+)?volumen\b")
_VOL_DOWN_RE = re.compile(r"\b(?:baja|bajar|reduce|reducir|menos)\s+(?:el\s+)?volumen\b")
_MIC_MUTE_OFF_RE = re.compile(
    r"\b(?:activa|activar|desmutea|desmutear|prende|prender)\s+(?:el\s+)?microfono\b"
)
_MIC_MUTE_ON_RE = re.compile(
    r"\b(?:silencia|silenciar|mutea|mutear|apaga|apagar)\s+(?:el\s+)?microfono\b"
)
_MUTE_ON_RE = re.compile(r"\b(?:silencia|silenciar|mutea|mutear|quita\s+el\s+sonido|sin\s+sonido)\b")
_MUTE_OFF_RE = re.compile(
    r"\b(?:quita\s+el\s+silencio|saca\s+el\s+silencio|desmutea|desmutear|activa\s+el\s+sonido|reactiva\s+el\s+sonido)\b"
)

_MEDIA_TOGGLE_RE = re.compile(
    r"\b(?:pausa|pausar|reproduce|reproducir|pon\s+pausa|pone\s+pausa|play|reanuda|reanudar)\b(?:\s+(?:la\s+)?(?:musica|video|cancion|audio))?"
)
_MEDIA_NEXT_RE = re.compile(
    r"\b(?:siguiente\s+(?:cancion|tema|pista|video)|cambia\s+de\s+cancion|pasa\s+la\s+cancion)\b"
)
_MEDIA_PREV_RE = re.compile(
    r"\b(?:cancion\s+anterior|tema\s+anterior|pista\s+anterior|anterior\s+cancion)\b"
)

_FULLSCREEN_RE = re.compile(r"\b(?:pantalla\s+completa|fullscreen)\b")
_FLOAT_RE = re.compile(r"\b(?:ventana\s+flotante|haz\s+flotante|pone\s+flotante)\b")
_PIN_RE = re.compile(r"\b(?:fija|fijar|clava|pin)\s+(?:esta\s+|la\s+)?ventana\b")
_CLOSE_WIN_RE = re.compile(r"\b(?:cierra|cerra|cerrar)\s+(?:esta\s+|la\s+)?ventana\b")
_LAUNCH_RE = re.compile(r"^(?:abre|abri|abrir|lanza|lanzar|inicia|iniciar)\s+(.+)$")

_TIME_RE = re.compile(r"\b(?:que\s+hora\s+es|que\s+hora\s+son|dime\s+la\s+hora|decime\s+la\s+hora)\b")
_DATE_RE = re.compile(r"\b(?:que\s+dia\s+es|que\s+dia\s+sea|que\s+fecha\s+es)\b")

# Weather intents
_WEATHER_RE = re.compile(
    r"\b(?:clima|tiempo|temperatura|grados|pronostico|va\s+a\s+llover|llueve|llovizna|hace\s+calor|hace\s+frio)\b"
)
_WEATHER_CITY_RE = re.compile(r"\ben\s+([a-z]+(?:\s+[a-z]+){0,2})$")

# Ryoku full-system intents
_BRIGHTNESS_UP_RE = re.compile(r"\b(?:sube|subi|subir|aumenta|aumentar|mas)\s+(?:el\s+)?brillo\b")
_BRIGHTNESS_DOWN_RE = re.compile(r"\b(?:baja|bajar|reduce|reducir|menos)\s+(?:el\s+)?brillo\b")
_NIGHTLIGHT_ON_RE = re.compile(
    r"\b(?:activa|activar|prende|prender|pon|pone)\s+(?:el\s+|la\s+)?(?:luz\s+nocturna|filtro\s+azul)\b"
)
_NIGHTLIGHT_OFF_RE = re.compile(
    r"\b(?:desactiva|desactivar|apaga|apagar|quita|saca)\s+(?:el\s+|la\s+)?(?:luz\s+nocturna|filtro\s+azul)\b"
)
_NIGHTLIGHT_TOGGLE_RE = re.compile(r"\b(?:luz\s+nocturna|filtro\s+azul)\b")
_GAMEMODE_ON_RE = re.compile(
    r"\b(?:activa|activar|inicia|iniciar|prende|pon|pone)\s+(?:el\s+)?modo\s+juego\b"
)
_GAMEMODE_OFF_RE = re.compile(
    r"\b(?:desactiva|desactivar|apaga|salir\s+del?|quita|saca)\s+(?:el\s+)?modo\s+juego\b"
)
_GAMEMODE_TOGGLE_RE = re.compile(r"\bmodo\s+juego\b")
_CAFFEINE_ON_RE = re.compile(
    r"\b(?:activa|activar|prende|pon)\s+(?:el\s+)?(?:modo\s+)?(?:cafeina|mantener\s+despierto)|no\s+suspendas\b"
)
_CAFFEINE_OFF_RE = re.compile(
    r"\b(?:desactiva|desactivar|apaga|quita|saca)\s+(?:el\s+)?(?:modo\s+)?cafeina\b"
)
_CAFFEINE_TOGGLE_RE = re.compile(r"\bcafeina\b")
_BT_ON_RE = re.compile(r"\b(?:activa|activar|prende|prender|enciende|encender)\s+(?:el\s+)?bluetooth\b")
_BT_OFF_RE = re.compile(r"\b(?:desactiva|desactivar|apaga|apagar)\s+(?:el\s+)?bluetooth\b")
_SCREENSHOT_RE = re.compile(
    r"\b(?:captura\s+de\s+pantalla|saca\s+una\s+captura|screenshot|pantallazo)\b"
)
_RECORD_RE = re.compile(r"\b(?:graba|grabar|grabacion\s+de)\s+(?:la\s+)?pantalla\b")
_OCR_RE = re.compile(r"\b(?:lee\s+el\s+texto\s+de\s+la\s+pantalla|hacer?\s+ocr|escanear?\s+texto)\b")
_COLOR_PICKER_RE = re.compile(r"\b(?:selector\s+de\s+color|elige\s+un\s+color|color\s+picker)\b")
_QR_RE = re.compile(r"\b(?:escanea|escanear|lee|leer)\s+(?:un\s+|el\s+)?(?:codigo\s+)?qr\b")
_SONGREC_RE = re.compile(
    r"\b(?:que\s+cancion\s+(?:esta\s+)?sonando|identifica\s+(?:esta\s+|la\s+)?cancion|reconoce\s+(?:esta\s+|la\s+)?cancion)\b"
)
_RADIO_RE = re.compile(r"\b(?:pon|pone|abre|abri|escuchar?)\s+(?:la\s+)?radio\b")
_PRESENT_RE = re.compile(r"\bmodo\s+presentacion\b")
_LOCK_RE = re.compile(r"\b(?:bloquea|bloquear)\s+(?:la\s+)?(?:pantalla|sesion|pc|computadora)\b")
_SUSPEND_RE = re.compile(
    r"\b(?:suspende|suspender)\s+(?:la\s+|el\s+)?(?:pc|computadora|equipo|sistema)\b"
)
_RELOAD_RYOKU_RE = re.compile(
    r"\b(?:recarga|recargar|reinicia|reiniciar)\s+(?:el\s+)?(?:ryoku|shell|escritorio)\b"
)
_RESTART_AUDIO_RE = re.compile(r"\b(?:reinicia|reiniciar|arregla|arreglar)\s+(?:el\s+)?audio\b")
_LAUNCHER_RE = re.compile(r"\b(?:abre|abri|abrir)\s+(?:el\s+)?(?:lanzador|launcher)\b")
_OVERVIEW_RE = re.compile(r"\b(?:vista\s+general|overview)\b")
_QUICKSETTINGS_RE = re.compile(r"\b(?:ajustes\s+rapidos|panel\s+rapido|quick\s+settings)\b")
_HUB_OPEN_RE = re.compile(
    r"\b(?:abre|abri|abrir)\s+(?:la\s+|los\s+)?(?:configuracion|ajustes|preferencias)(?:\s+de\s+(.+))?$"
)
_SYSINFO_RE = re.compile(
    r"\b(?:como\s+esta\s+(?:la\s+pc|el\s+sistema|la\s+computadora)|estado\s+del\s+sistema|cuanta\s+ram|cuanto\s+disco|uso\s+de\s+(?:ram|memoria|disco|cpu)|info\s+del\s+sistema)\b"
)
_DOCTOR_RE = re.compile(
    r"\b(?:revisa|chequea|estado|salud)\s+(?:el\s+sistema\s+|de\s+)?ryoku\b|\bryoku\s+doctor\b"
)
_CAPABILITIES_RE = re.compile(
    r"\b(?:(?:tienes|tenes|no\s+puedes|puedes)\s+(?:acceso\s+a\s+(?:internet|el\s+sistema|ryoku)|navegar\s+por\s+internet)|que\s+puedes\s+hacer)\b"
)

_NOISE_WORDS = frozenset({"oh", "ah", "eh", "hm", "hmm", "mm", "mmm", "uh", "um", "ok", "si", "no"})


def normalize_utterance(text: str) -> str:
    """Rioplatense-aware normalization for deterministic intent matching."""
    return canonicalize_rioplatense(text)


def is_meaningful_utterance(text: str) -> bool:
    """Filter out 1-syllable breath/noise artifacts so they never trigger an LLM turn."""
    norm = strip_accents_lower(text)
    if len(norm) < 3:
        return False
    words = norm.split()
    if len(words) == 1 and words[0] in _NOISE_WORDS:
        return False
    return True


def _parse_workspace_number(token: str) -> int | None:
    if token.isdigit():
        num = int(token)
        return num if 1 <= num <= 10 else None
    return SPANISH_NUMBERS.get(token)


def parse_desktop_action(utterance: str) -> DesktopAction | None:
    """Match an utterance against the allowlisted Rioplatense desktop, Ryoku, web, and weather policy."""
    norm = normalize_utterance(utterance)
    if not norm:
        return None

    # Strip polite Rioplatense/Spanish openers like "puedes ...", "me podrias ..."
    norm = _POLITE_PREFIX_RE.sub("", norm).strip()
    if not norm:
        return None

    # Do not hijack complex multi-clause prompts intended for the AI brain.
    if len(norm.split()) > 14:
        return None

    # Gentle Shell GPUI direct control (tabs, workspaces, sessions, built-in browser)
    if m := _GS_NEW_AGENT_PROMPT_RE.search(norm):
        task = m.group(1).strip()
        if task:
            return DesktopAction(
                kind="gs_new_agent_prompt",
                argument=task,
                confirmation_text="Abriendo un agente nuevo en Gentle Shell con tu pedido.",
            )

    if _GS_NEW_AGENT_RE.search(norm):
        return DesktopAction(
            kind="gs_new_agent",
            argument="",
            confirmation_text="Abriendo una pestana de agente nueva en Gentle Shell.",
        )

    if _GS_NEW_TERMINAL_RE.search(norm):
        return DesktopAction(
            kind="gs_new_terminal",
            argument="",
            confirmation_text="Abriendo una terminal nueva en Gentle Shell.",
        )

    if _GS_WORKSPACES_RE.search(norm):
        return DesktopAction(kind="gs_workspaces", argument="", confirmation_text="")

    if m := _GS_CREATE_WS_RE.search(norm):
        return DesktopAction(
            kind="gs_create_workspace",
            argument=m.group(1).strip(),
            confirmation_text=f"Creando el workspace {m.group(1).strip()} en Gentle Shell.",
        )

    if m := _GS_SWITCH_WS_RE.search(norm):
        return DesktopAction(
            kind="gs_switch_workspace",
            argument=m.group(1).strip(),
            confirmation_text=f"Cambiando al workspace {m.group(1).strip()} en Gentle Shell.",
        )

    if _GS_SESSIONS_RE.search(norm):
        return DesktopAction(kind="gs_sessions", argument="", confirmation_text="")

    if m := _GS_OPEN_SITE_RE.search(norm):
        target = re.sub(r"^(?:el|la|los|las)\s+", "", m.group(1).strip())
        kb = load_rioplatense_kb()
        if target in kb.web_shortcuts:
            url, label = kb.web_shortcuts[target]
            return DesktopAction(
                kind="gs_open_url",
                argument=url,
                confirmation_text=f"Abriendo {label} en el navegador de Gentle Shell.",
            )

    # YouTube & browser search intents (opens in Gentle Shell GPUI internal browser by default; Chrome if requested)
    use_chrome = bool(re.search(r"\ben\s+(?:google\s+)?chrome\b", norm))
    url_kind = "open_url_chrome" if use_chrome else "open_url"
    clean_for_web = re.sub(r"\s+\ben\s+(?:google\s+)?chrome\b", "", norm).strip()

    if m := (_YOUTUBE_AND_SEARCH_RE.search(clean_for_web) or _IN_YOUTUBE_RE.search(clean_for_web)):
        query = m.group(1).strip()
        if query:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
            return DesktopAction(
                kind=url_kind,
                argument=url,
                confirmation_text=f"Buscando {query} en YouTube.",
            )

    if m := _GOOGLE_BROWSER_SEARCH_RE.search(clean_for_web):
        query = m.group(1).strip()
        if query:
            url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
            return DesktopAction(
                kind=url_kind,
                argument=url,
                confirmation_text=f"Buscando {query} en Google.",
            )

    # Weather (real-time Open-Meteo)
    if (_WEATHER_RE.search(norm) and "tiempo" not in norm) or re.search(
        r"\b(?:como\s+esta\s+el\s+tiempo|el\s+tiempo\s+(?:hoy|manana|en))\b", norm
    ):
        if _WEATHER_RE.search(norm):
            tomorrow = "manana" in norm
            city = ""
            if cm := _WEATHER_CITY_RE.search(norm):
                cand = cm.group(1).strip()
                if cand not in ("hoy", "manana", "mi ciudad", "este momento", "la zona"):
                    city = cand
            arg = f"{'tomorrow' if tomorrow else 'today'}|{city}"
            return DesktopAction(kind="weather", argument=arg, confirmation_text="")

    if _TIME_RE.search(norm):
        return DesktopAction(kind="time", argument="", confirmation_text="")

    if _DATE_RE.search(norm):
        return DesktopAction(kind="date", argument="", confirmation_text="")

    if _CAPABILITIES_RE.search(norm):
        return DesktopAction(
            kind="capabilities",
            argument="",
            confirmation_text=(
                "Si, tengo acceso a internet con Obscura, puedo abrir paginas y buscar en YouTube, "
                "consultar el clima en vivo, controlar todo Ryoku y manejar Gentle Shell abriendo agentes, terminales y workspaces."
            ),
        )

    # Ryoku system status & health
    if _SYSINFO_RE.search(norm):
        return DesktopAction(kind="ryoku_sysinfo", argument="", confirmation_text="")

    if _DOCTOR_RE.search(norm):
        return DesktopAction(kind="ryoku_doctor", argument="", confirmation_text="")

    # Ryoku system toggles & tools
    if _BRIGHTNESS_UP_RE.search(norm):
        return DesktopAction(
            kind="ryoku_brightness", argument="up", confirmation_text="Subiendo el brillo."
        )

    if _BRIGHTNESS_DOWN_RE.search(norm):
        return DesktopAction(
            kind="ryoku_brightness", argument="down", confirmation_text="Bajando el brillo."
        )

    if _NIGHTLIGHT_ON_RE.search(norm):
        return DesktopAction(
            kind="ryoku_nightlight", argument="on", confirmation_text="Luz nocturna activada."
        )

    if _NIGHTLIGHT_OFF_RE.search(norm):
        return DesktopAction(
            kind="ryoku_nightlight", argument="off", confirmation_text="Luz nocturna desactivada."
        )

    if _NIGHTLIGHT_TOGGLE_RE.search(norm):
        return DesktopAction(
            kind="ryoku_nightlight", argument="", confirmation_text="Alternando luz nocturna."
        )

    if _GAMEMODE_ON_RE.search(norm):
        return DesktopAction(
            kind="ryoku_gamemode", argument="start", confirmation_text="Modo juego activado."
        )

    if _GAMEMODE_OFF_RE.search(norm):
        return DesktopAction(
            kind="ryoku_gamemode", argument="stop", confirmation_text="Modo juego desactivado."
        )

    if _GAMEMODE_TOGGLE_RE.search(norm):
        return DesktopAction(
            kind="ryoku_gamemode", argument="toggle", confirmation_text="Alternando modo juego."
        )

    if _CAFFEINE_ON_RE.search(norm):
        return DesktopAction(
            kind="ryoku_caffeine", argument="start", confirmation_text="Modo cafeina activado."
        )

    if _CAFFEINE_OFF_RE.search(norm):
        return DesktopAction(
            kind="ryoku_caffeine", argument="stop", confirmation_text="Modo cafeina desactivado."
        )

    if _CAFFEINE_TOGGLE_RE.search(norm):
        return DesktopAction(
            kind="ryoku_caffeine", argument="toggle", confirmation_text="Alternando modo cafeina."
        )

    if _BT_ON_RE.search(norm):
        return DesktopAction(
            kind="ryoku_bluetooth", argument="on", confirmation_text="Bluetooth encendido."
        )

    if _BT_OFF_RE.search(norm):
        return DesktopAction(
            kind="ryoku_bluetooth", argument="off", confirmation_text="Bluetooth apagado."
        )

    if _SCREENSHOT_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-shell|screenshot",
            confirmation_text="Abriendo captura de pantalla.",
        )

    if _RECORD_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-cmd-record",
            confirmation_text="Alternando grabacion de pantalla.",
        )

    if _OCR_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-cmd-ocr",
            confirmation_text="Abriendo lectura de texto en pantalla.",
        )

    if _COLOR_PICKER_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-cmd-color-picker",
            confirmation_text="Abriendo selector de color.",
        )

    if _QR_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-cmd-qr-scan", confirmation_text="Abriendo escaner QR."
        )

    if _SONGREC_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-cmd-songrec", confirmation_text="Identificando la cancion."
        )

    if _RADIO_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-cmd-radio", confirmation_text="Abriendo la radio."
        )

    if _PRESENT_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-cmd-present",
            confirmation_text="Alternando modo presentacion.",
        )

    if _LOCK_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-shell|lock", confirmation_text="Bloqueando pantalla."
        )

    if _SUSPEND_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-shell|suspend", confirmation_text="Suspendiendo el equipo."
        )

    if _RELOAD_RYOKU_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-shell|reload", confirmation_text="Recargando Ryoku."
        )

    if _RESTART_AUDIO_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-restart-audio", confirmation_text="Reiniciando el audio."
        )

    if _LAUNCHER_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-shell|launcher", confirmation_text="Abriendo lanzador."
        )

    if _OVERVIEW_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-shell|overview", confirmation_text="Vista general."
        )

    if _QUICKSETTINGS_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd",
            argument="ryoku-shell|quicksettings",
            confirmation_text="Abriendo ajustes rapidos.",
        )

    if m := _HUB_OPEN_RE.search(norm):
        section_raw = (m.group(1) or "").strip()
        section_raw = re.sub(r"^(?:el|la|los|las|ryoku)\s*", "", section_raw).strip()
        if not section_raw or section_raw == "ryoku":
            return DesktopAction(
                kind="ryoku_cmd",
                argument="ryoku-shell|hub|open",
                confirmation_text="Abriendo configuracion de Ryoku.",
            )
        if section_raw in RYOKU_HUB_SECTIONS:
            sec, label = RYOKU_HUB_SECTIONS[section_raw]
            return DesktopAction(
                kind="ryoku_cmd",
                argument=f"ryoku-shell|hub|open|{sec}",
                confirmation_text=f"Abriendo {label}.",
            )

    # Hyprland workspaces & windows
    if _WORKSPACE_NEXT_RE.search(norm):
        return DesktopAction(kind="workspace", argument="e+1", confirmation_text="Espacio siguiente.")

    if _WORKSPACE_PREV_RE.search(norm):
        return DesktopAction(kind="workspace", argument="e-1", confirmation_text="Espacio anterior.")

    if m := (_WORKSPACE_RE.search(norm) or _WORKSPACE_SHORT_RE.match(norm)):
        ws = _parse_workspace_number(m.group(1))
        if ws is not None:
            return DesktopAction(kind="workspace", argument=str(ws), confirmation_text=f"Espacio {ws}.")
        return None

    # Audio & Media
    if m := _VOL_SET_RE.search(norm):
        pct = max(0, min(100, int(m.group(1))))
        return DesktopAction(
            kind="volume_set", argument=str(pct), confirmation_text=f"Volumen al {pct} por ciento."
        )

    if _MIC_MUTE_OFF_RE.search(norm):
        return DesktopAction(kind="mic_mute_set", argument="0", confirmation_text="Microfono activado.")

    if _MIC_MUTE_ON_RE.search(norm):
        return DesktopAction(
            kind="mic_mute_set", argument="1", confirmation_text="Microfono silenciado."
        )

    if _MUTE_OFF_RE.search(norm):
        return DesktopAction(kind="mute_set", argument="0", confirmation_text="Sonido activado.")

    if _MUTE_ON_RE.search(norm):
        return DesktopAction(kind="mute_set", argument="1", confirmation_text="Audio silenciado.")

    if _VOL_UP_RE.search(norm):
        return DesktopAction(kind="volume_delta", argument="5%+", confirmation_text="Volumen arriba.")

    if _VOL_DOWN_RE.search(norm):
        return DesktopAction(kind="volume_delta", argument="5%-", confirmation_text="Volumen abajo.")

    if _MEDIA_NEXT_RE.search(norm):
        return DesktopAction(kind="media", argument="next", confirmation_text="Siguiente pista.")

    if _MEDIA_PREV_RE.search(norm):
        return DesktopAction(kind="media", argument="previous", confirmation_text="Pista anterior.")

    if _MEDIA_TOGGLE_RE.fullmatch(norm):
        return DesktopAction(kind="media", argument="play-pause", confirmation_text="Listo.")

    if _FULLSCREEN_RE.search(norm):
        return DesktopAction(kind="fullscreen", argument="0", confirmation_text="Pantalla completa.")

    if _FLOAT_RE.search(norm):
        return DesktopAction(kind="toggle_floating", argument="", confirmation_text="Ventana flotante.")

    if _PIN_RE.search(norm):
        return DesktopAction(
            kind="ryoku_cmd", argument="ryoku-cmd-pin", confirmation_text="Ventana fijada."
        )

    if _CLOSE_WIN_RE.search(norm):
        return DesktopAction(kind="close_window", argument="", confirmation_text="Ventana cerrada.")

    # Launch allowlisted local apps OR web shortcuts (opens inside Gentle Shell GPUI internal browser by default)
    if m := _LAUNCH_RE.match(clean_for_web):
        target = re.sub(r"^(?:el|la|los|las)\s+", "", m.group(1).strip())
        if target in APP_ALLOWLIST:
            command, label = APP_ALLOWLIST[target]
            return DesktopAction(
                kind="launch_app", argument=command, confirmation_text=f"Abriendo {label}."
            )
        kb = load_rioplatense_kb()
        if target in kb.web_shortcuts:
            url, label = kb.web_shortcuts[target]
            return DesktopAction(kind=url_kind, argument=url, confirmation_text=f"Abriendo {label}.")

    return None
