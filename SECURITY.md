# Security Policy

## Threat Model

Omi executes local desktop and system actions triggered by voice input. Because speech recognition can mishear words or capture background audio, security is enforced by architecture rather than prompt instructions alone:

1. **No Arbitrary Shell Execution:** Every desktop, Ryoku, Hyprland, PipeWire, and Gentle Shell command is executed via `asyncio.create_subprocess_exec(..., shell=False)` using explicit argument vectors derived from a strict allowlist (`omi.domain.policy`).
2. **Validated Parameters:** Workspace numbers are bounded (`1..10`), volumes are clamped (`0..100`), Gentle Shell workspace names match `^[a-zA-Z0-9._-]{1,40}$`, and URLs must parse cleanly as `http://` or `https://` with a non-empty host.
3. **Owner-Only Local IPC:** The Unix domain socket (`$XDG_RUNTIME_DIR/ryoku-omi.sock`) is created with mode `0600` inside the user's private runtime directory. No TCP ports are exposed.
4. **Local-First Audio Privacy:** Microphone capture, Silero VAD, Faster-Whisper STT, Piper TTS, and Ollama fast chat run locally on the host. Outbound network calls happen only for Open-Meteo weather, Obscura web fetches, or when delegating to an external coding agent session in Gentle Shell.

## Reporting a Vulnerability

If you discover a command-injection path, allowlist bypass, or IPC privilege issue, please open a private security advisory on GitHub or contact the maintainer directly before public disclosure.
