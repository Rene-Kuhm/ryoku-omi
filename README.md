# Ryoku Omi

Decoupled local Spanish voice assistant for **Arch + Hyprland (Ryoku) + Quickshell** integrated with **Gentle Shell GPUI / `gentle-shell-server`**.

## Architecture

- **`plugin/omi/` (Quickshell QML):** Thin Ryoku `framePopout` overlay (`Widget.qml` + persistent `service/Main.qml`) using `Ryoku.PluginKit` (`WaveMeter`, `Card`, `MicroLabel`, `Theme`). Communicates exclusively via `omi-ctl` over a local Unix socket (`$XDG_RUNTIME_DIR/ryoku-omi.sock`).
- **`daemon/` (Python hexagonal core):**
  - `omi/domain/`: State machine (`idle -> listening -> transcribing -> thinking -> speaking`), clean `Protocol` ports (`AudioCapturePort`, `AudioPlaybackPort`, `STTPort`, `TTSPort`, `BrainPort`, `DesktopToolsPort`), allowlisted Spanish desktop intent policy (`policy.py`), and markdown-to-speech sanitizer (`speech_text.py`).
  - `omi/adapters/`:
    - `audio_pipewire.py`: PipeWire `pw-record` capture (16kHz mono s16le, RMS level meter, energy VAD) + `pw-play` playback with instant cancel.
    - `stt_whisper.py`: Local Spanish STT via `faster-whisper` (`base`, CPU `int8`, ~220ms warm).
    - `tts_piper.py`: Local Spanish TTS via `piper-tts` (`es_AR-daniela-high`, ~167ms warm, sentence-streaming).
    - `brain_hybrid.py` + `brain_gentle_shell.py`: Two-tier brain — `fast` mode answers conversational speech in <500ms via local Ollama (`bolt-fast:latest`, ~88ms TTFT) and delegates coding/workspace tasks asynchronously to `gentle-shell-server` RPC / `gentle-shell-gpui -p <prompt>`; `rpc` and `new_tab` modes talk directly to Gentle Shell.
    - `tools_hyprland.py`: Safe, `shell=False` execution of allowlisted `hyprctl` and `wpctl` actions.
    - `ipc_server.py`: Owner-only (`0600`) Unix domain socket JSONL server.

## Usage

- **Hands-free (no button needed):** Enabled by default (`Omi: Auto`). Say **"Omi, cambia al escritorio 2"**, **"Omi, pausa la musica"**, **"Omi, baja el volumen"**, or **"Omi, revisa los tests"** in one breath. After answering, Omi stays in a 6-second follow-up window so you can keep talking naturally.
- **Toggle overlay:** `Super + Alt + D` (runs `ryoku-shell plugin omi`; `Super + D` is Ryoku's default Maximize bind).
- **CLI control:**
  - `omi-ctl status`
  - `omi-ctl toggle | listen | stop | cancel`
  - `omi-ctl send "revisa los tests"`
  - `omi-ctl sessions` / `omi-ctl set-session <id|auto>`
  - `omi-ctl set-mode rpc|new_tab` / `omi-ctl set-speak on|off` / `omi-ctl set-hands-free on|off`
- **Service management:**
  - `systemctl --user status ryoku-omi.service`
  - `journalctl --user -u ryoku-omi.service -f`
- **Custom Rioplatense aliases:** create `~/.config/ryoku-omi/rioplatense_custom.json` to extend hotwords, phonetic fixes, idioms, or web shortcuts.

## Extending to OpenAI Realtime (or another backend)

Implement `STTPort` / `TTSPort` / `BrainPort` (or a combined realtime adapter) under `daemon/src/omi/adapters/` and select it in `daemon/src/omi/cli.py` without changing `plugin/omi/` or `omi/domain/`.
