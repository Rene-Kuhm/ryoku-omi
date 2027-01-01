# Ryoku Omi — Decoupled Local Voice Assistant

Project root: `/home/tecnodespegue/Projects/ryoku-omi`
Branch: `feat/omi-voice-assistant`

## Specs

- **S1 — Decoupled architecture:** Separate the Quickshell QML overlay (`plugin/omi/`) from a standalone voice daemon (`daemon/`) communicating over local IPC (`$XDG_RUNTIME_DIR/ryoku-omi.sock` + `omi-ctl` JSONL client). Keep STT, TTS, Brain, Audio, and Desktop Tools behind clean interchangeable ports so OpenAI Realtime or other backends can be plugged in later without touching the UI or state machine.
- **S2 — Local Spanish voice pipeline (v1):** 100% local Spanish speech-to-text via `faster-whisper` (CPU `int8`, `language="es"`) and text-to-speech via `piper-tts` (Spanish voice model), capturing and playing audio through PipeWire (`pw-record` / `pw-play`) with live RMS level telemetry, automatic silence detection (VAD), and clean cancellation/barge-in.
- **S3 — Gentle Shell GPUI / Server brain integration:** Default `BrainPort` adapter connects to `gentle-shell-server` (`list --json` and `rpc <id>` using Pi's JSONL RPC protocol with streaming `text_delta` and `agent_settled`), supports switching target session or opening a new tab via `gentle-shell-gpui -p <prompt>`, and strips markdown/code noise before speech synthesis.
- **S4 — Safe Hyprland & PipeWire desktop tools:** Fast local Spanish intent router with an explicit safety policy allowlist for `hyprctl` (switch workspace, fullscreen, close active window, launch allowlisted apps) and `wpctl` (volume up/down, mute/unmute) without executing arbitrary shell commands from voice.
- **S5 — Native Ryoku Quickshell plugin & Hyprland toggle:** Plugin manifest + `service/Main.qml` (persistent IPC client) + `content/Widget.qml` (using `Ryoku.PluginKit`, `WaveMeter`, state indicator, live captions/transcript, session selector, manual text input, and listen/stop/cancel controls), loaded via `RYOSTORE_PLUGINS_DIR` drop-in, enabled as `framePopout` in `~/.config/ryoku/plugins.json`, and toggled with `SUPER + D` (`ryoku-shell plugin omi`) in `~/.config/hypr/user.lua`, with a `systemd --user` service (`ryoku-omi.service`) supervising the daemon.

## Tasks

- [x] **T1** (S1, S2, S3, S4) — Build hexagonal voice daemon (`daemon/`), adapters (PipeWire, Faster-Whisper, Piper, Gentle Shell RPC/GPUI, Hyprland/wpctl policy & tools, Unix socket IPC + `omi-ctl`), and unit tests | Route: inline | Commit: recorded on branch
- [x] **T2** (S2) — Install Python dependencies via `uv` and download local Spanish Faster-Whisper (`small`, `int8`) and Piper (`es_AR-daniela-high`) voice models | Route: inline | Commit: recorded on branch
- [x] **T3** (S1, S5) — Build Ryoku Quickshell plugin (`plugin/omi/manifest.json`, `service/Main.qml`, `content/Widget.qml`) | Route: inline | Commit: recorded on branch
- [x] **T4** (S5) — Install `ryoku-omi.service`, `ryoku-shell.service` `RYOSTORE_PLUGINS_DIR` drop-in, enable `omi` in `~/.config/ryoku/plugins.json`, and bind `SUPER + ALT + D` in `~/.config/hypr/user.lua` (preserving Ryoku's `SUPER + D` Maximise bind) | Route: inline | Commit: recorded on branch
- [x] **T5** (S1-S5) — Verify daemon unit tests (31 passed), IPC round-trip, Piper->Whisper Spanish smoke check, Gentle Shell live session listing, `discover.sh`, live `ryoku-omi.service` / `ryoku-shell.service`, and Hyprland bind | Route: inline | Commit: 4ef67cd
- [x] **T6** (S1, S2, S4, S5) — Replace static RMS threshold with real-time neural Silero VAD (32ms frames, 350ms pre-roll, 0.65s silence cutoff), pre-warm Whisper + Piper at startup (`local_files_only=True`), add sentence-streaming TTS (`SentenceBuffer` + concurrent speech worker), add hands-free `"Omi, ..."` wake-word standby + 6s conversational follow-up window + audio chimes + expanded media/mic/workspace local orders + Quickshell `Omi: Auto` toggle | Route: inline | Commit: 0963259
- [x] **T7** (S1, S2, S3, S5) — Add two-tier `HybridVoiceBrain` (`OllamaFastBrain` with local `bolt-fast:latest` ~88ms TTFT + async `GentleShellBrain` delegation), switch default Whisper to `base` (~219ms), tighten VAD silence cutoff to `0.48s`, filter 1-syllable noise artifacts, add 0ms local time/date intents, pre-warm Ollama at startup, and add `Rapido+GS / GS RPC / GS Tab` cycle button in Quickshell | Route: inline | Commit: 94a8d90
- [x] **T8** (S1, S4) — Expand Omi with full allowlisted Ryoku system control (`ryoku-shell`, `ryoku-cmd-*`, `ryoku-bluetooth-power`, `ryoku-sysinfo`, `ryoku doctor`), live Spanish weather via Open-Meteo + `ipwho.is` (`weather_open_meteo.py`), and headless web browsing via local Obscura Rust browser + open Spanish feeds (`web_obscura.py` + `[WEB:]` routing in `HybridVoiceBrain`) | Route: inline | Commit: 431fdaf
- [x] **T9** (S1, S2, S4) — Build data-driven Rioplatense Spanish NLU Knowledge Base (`data/rioplatense_kb.json` + `domain/rioplatense.py`, user-extensible via `~/.config/ryoku-omi/rioplatense_custom.json`), inject Whisper `hotwords` + `beam_size=2` + `repetition_penalty`, add YouTube/web shortcuts in Chrome, add semantic `[TOOL:]` LLM routing + `[WEB:]` placeholder guardrail + Argentine voseo persona, and block `"Soy Omi"` false wake triggers | Route: inline | Commit: 055f5cb
- [x] **T10** (S1, S3, S4) — Fix real-session errors from logs: map `ShowTube` -> `youtube`, iteratively strip leading conversational fillers (`ok`, `a ver`, `bueno`, etc.), carry recent voice context when delegating referential prompts (`A ver, dile a Gentle Shell`) to Gentle Shell, combine `ryoku doctor --check` + `ryoku-sysinfo` for Ryoku health checks, remove forced slang spam and internet contradiction from `OllamaFastBrain` prompt, and fix clean instant daemon exit on SIGTERM | Route: inline | Commit: recorded on branch

## Log

- **L1:** "como podemos incorporar omi como asistente de voz al sistema omarchy ya lo iso"
- **L2:** "quisiera armar un plugin desacoplado Armar un plugin desacoplado en plugins: separás el overlay QML de un daemon de voz con puertos intercambiables (STT/TTS local o Realtime + bridge a hyprctl y tu agente CLI). Lleva un poco más de trabajo inicial, pero funciona nativo en español, no se rompe con actualizaciones de Omarchy y queda integrado limpio con Ryoku."
- **L3:** User answers: A1 = "100% local en español (Faster-Whisper + Piper) — gratis, privado y listo para sumar Realtime después"; A2 = "gentle shell gpui"; A3 = "Toggle con atajo en Hyprland (ej. Super + D) vía ryoku-shell plugin".
- **L4:** "necesitamos mejorar para que sea mas rapido y fluido que me conteste enseguida y en lo posible que si doy una orden lo haga sin tener que yo tocar un boton"
- **L5:** "necesito que me conteste mas rapido"
- **L6:** "hay alguna forma de activar omi sin tener que apretar el boton escuchar"
- **L7:** "omi no entiende lo que le pregunto me contesta cualquier cosa"
- **L8:** "sigue respondiendo mal" (root cause found: ALC897 Rear Mic had +60 dB gain with 11.30% clipping; lowered to Boost=1 Capture=50 -> 0.00% clipping)
- **L9:** "escucha necesito que tenga acceso a ryoku entero y que tenga acceso a datos metereologicos y que pueda navegar por internet tambien si necesita un navegador para hacerlo hay un proyecto creado en lenguaje blood"
- **L10:** "revisa busca y crea una base solida para que logre entender todo lo que le diga que usa la enciclopedia rio platense para entender como hablo o busca tu la mejor forma para que me entienda siempre"
