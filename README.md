# Ryoku Omi

Decoupled, local-first Spanish (Rioplatense-aware) voice assistant for **Arch Linux + Hyprland (Ryoku) + Quickshell**, integrated with **Gentle Shell GPUI**, **Ollama**, **Open-Meteo**, and the **Obscura** headless browser.

## Highlights

- **Hexagonal & decoupled:** Thin Quickshell QML overlay (`plugin/omi/`) communicating over an owner-only (`0600`) Unix socket (`$XDG_RUNTIME_DIR/ryoku-omi.sock`) with a standalone voice daemon (`daemon/`). Every engine (STT, TTS, Audio, Brain, Weather, Web, Desktop Tools) sits behind a `Protocol` port.
- **Hands-free & fast:** Always-on real-time **Silero neural VAD** (32ms frames, 350ms pre-roll), **Faster-Whisper `small`** (`int8`, Rioplatense `hotwords`, hallucination filtering), **Supertonic-3 ONNX** 44.1kHz local Spanish male TTS (`M1`–`M5`, switchable live via `omi-ctl set-voice`, with automatic fallback to Piper `es_MX-ald-medium` or optional Edge `es-AR-TomasNeural`), and **Ollama `bolt-fast:latest`** (`~90ms` TTFT).
- **No capability ceiling via Gentle Shell GPUI:** Opens websites and YouTube directly inside `gentle-shell-gpui --open-url` (or Chrome on request) and escalates open-ended/complex tasks automatically to a live autonomous agent tab (`gentle-shell-gpui -p`).
- **Rioplatense NLU knowledge base:** Data-driven lexicon (`daemon/src/omi/data/rioplatense_kb.json`, extensible via `~/.config/ryoku-omi/rioplatense_custom.json`) handling voseo, lunfardo, and yeísmo phonetic ASR repairs.
- **Full safe OS & Gentle Shell GPUI control:** Strict `shell=False` allowlist for Ryoku (`ryoku-shell`, `ryoku-cmd-*`, `ryoku-bluetooth-power`, `ryoku-sysinfo`), Hyprland, WirePlumber, `playerctl`, Chrome/YouTube shortcuts, and `gentle-shell-gpui` (`--tab a|t`, `-p`, `--open-url`, `workspace`) + `gentle-shell-server` Pi JSONL RPC.

## Quickstart

```bash
# 1. Install dependencies, systemd user service, and Ryoku plugin drop-in
make install

# 2. Download local Spanish Piper + Faster-Whisper models
make models

# 3. Verify daemon status
make status
```

Bind the overlay toggle in `~/.config/hypr/user.lua`:

```lua
hl.bind("SUPER + ALT + D", hl.dsp.exec_cmd("ryoku-shell plugin omi"))
```

## Example Voice Commands (Hands-Free)

- **Wake & chat:** *"Hola, Omi, ¿qué hora es?"*, *"Hola, Omi, explicame qué es Docker"*
- **Gentle Shell GPUI:** *"Abrí un agente nuevo en Gentle Shell"*, *"Abrí una terminal en Gentle Shell"*, *"¿Qué workspaces tengo en Gentle Shell?"*, *"Revisá los tests del repositorio"*
- **Ryoku & Hyprland:** *"¿Cómo está la compu?"*, *"Revisá el sistema Ryoku"*, *"Activá la luz nocturna"*, *"Bajá el brillo"*, *"Activá el modo juego"*, *"Prendé el Bluetooth"*, *"Cambiá al escritorio dos"*, *"Sacá una captura de pantalla"*
- **Weather & Internet:** *"¿Qué temperatura dan hoy?"*, *"¿Va a llover mañana?"*, *"¿Cuánto está el dólar hoy?"*, *"Abrime YouTube y buscame Soda Stereo"*, *"Buscá en internet novedades de Arch Linux"*

## Operations & Quality Gates

```bash
make check    # ruff lint + format check + mypy + pytest + JSON/shell checks
make status   # systemd status + omi-ctl snapshot
make logs     # live journalctl stream
make restart  # restart ryoku-omi.service
```

See [docs/architecture.md](docs/architecture.md), [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
