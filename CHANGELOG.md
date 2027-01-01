# Changelog

All notable changes to Ryoku Omi are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2027-01-01

### Added
- **Hexagonal Voice Daemon (`daemon/`):** Pure domain state machine (`idle -> listening -> transcribing -> thinking -> speaking`), Protocol ports (`AudioCapturePort`, `AudioPlaybackPort`, `STTPort`, `TTSPort`, `WeatherPort`, `WebBrowserPort`, `BrainPort`, `DesktopToolsPort`), and owner-only (`0600`) Unix socket JSONL IPC server with `omi-ctl`.
- **Local Spanish Audio Pipeline:** PipeWire `pw-record`/`pw-play` adapter with real-time neural Silero VAD (32ms frames, 350ms pre-roll, 0.65s silence cutoff), synthesized audio chimes, Faster-Whisper `small` (`int8`) with Rioplatense hotwords and hallucination filtering, and Piper `es_AR-daniela-high` with sentence-streaming TTS (`SentenceBuffer`).
- **Hands-Free Mode:** Always-on Silero VAD standby listening for `"Omi"` / `"Asistente"` with one-breath command execution and a conversational follow-up window.
- **Rioplatense Spanish NLU Knowledge Base:** Data-driven JSON lexicon (`rioplatense_kb.json`, user-extensible via `~/.config/ryoku-omi/rioplatense_custom.json`) covering phonetic ASR repairs, voseo imperatives, lunfardo/idioms, filler vocatives, and web shortcuts.
- **Two-Tier Hybrid Brain:** Instant local Ollama voice tier (`bolt-fast:latest`, <100ms TTFT) with semantic `[TOOL:]` / `[WEB:]` routing and asynchronous delegation (with recent voice context) to `gentle-shell-server` RPC (Pi JSONL protocol) and `gentle-shell-gpui`.
- **Full Ryoku, Gentle Shell GPUI, Weather & Web Integrations:** Allowlisted controls for Ryoku (`ryoku-shell`, `ryoku-cmd-*`, `ryoku-bluetooth-power`, `ryoku-sysinfo`), Hyprland, WirePlumber, `playerctl`, `gentle-shell-gpui` (`--tab a|t`, `-p`, `--open-url`, `workspace`), Open-Meteo real-time weather, and Obscura Rust headless browser + open Spanish feeds.
- **Native Ryoku Quickshell Plugin (`plugin/omi/`):** `framePopout` overlay using `Ryoku.PluginKit` (`WaveMeter`, `Card`, `MicroLabel`, `Theme`) with persistent `service/Main.qml`, session selector, mode toggles, and keyboard fallback.
- **Enterprise Engineering Tooling:** `Makefile`, idempotent `scripts/install.sh` / `uninstall.sh`, GitHub Actions CI (`ruff`, `mypy`, `pytest`, JSON validation), `SECURITY.md`, `CONTRIBUTING.md`, and `docs/architecture.md`.
