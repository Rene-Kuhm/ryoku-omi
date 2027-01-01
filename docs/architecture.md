# Architecture

Ryoku Omi separates **presentation** (Quickshell QML), **orchestration & NLU** (hexagonal Python domain), and **runtime engines** (PipeWire, Silero VAD, Faster-Whisper, Kokoro-82M ONNX, Ollama, Obscura, Ryoku CLI, and Gentle Shell GPUI).

## High-Level Topology

```mermaid
flowchart LR
    UI["Ryoku Quickshell Plugin\n(plugin/omi QML)"] <-->|"JSONL over Unix Socket (0600)\nomi-ctl"| IPC["UnixIPCServer\n(omi.adapters.ipc_server)"]
    IPC <--> ORCH["OmiOrchestrator\n(omi.domain.orchestrator)"]

    ORCH --> CAP["PipeWireAudioCapture\n(pw-record + Silero VAD)"]
    ORCH --> PLAY["PipeWireAudioPlayback\n(pw-play + chimes)"]
    ORCH --> STT["FasterWhisperSTT\n(CTranslate2 int8 + hotwords)"]
    ORCH --> TTS["KokoroTTS\n(Kokoro-82M ONNX em_alex es-419 + SentenceBuffer)"]

    ORCH --> TOOLS["HyprlandDesktopTools\n(policy.py allowlist, shell=False)"]
    TOOLS --> RYOKU["Ryoku / Hyprland / wpctl / playerctl"]
    TOOLS --> GSUI["gentle-shell-gpui\n(--tab, -p, --open-url, workspace)"]
    TOOLS --> WEATHER["OpenMeteoWeather\n(ipwho.is + Open-Meteo)"]

    ORCH --> BRAIN["HybridVoiceBrain"]
    BRAIN --> OLLAMA["OllamaFastBrain\n(bolt-fast:latest, ~90ms TTFT)"]
    BRAIN --> WEB["ObscuraWebBrowser\n(Obscura Rust + RSS/Wiki)"]
    BRAIN --> GSRPC["GentleShellBrain\n(gentle-shell-server Pi JSONL RPC)"]
```

## Two-Stage NLU & Latency Budget

1. **Audio capture & VAD:** Real-time Silero ONNX runs on 32ms frames (`512` samples at 16 kHz) with a 350ms pre-roll buffer and 650ms post-speech silence cutoff.
2. **STT + Rioplatense repair (~600ms warm on CPU):** Faster-Whisper `small` (`int8`) decodes with Rioplatense `hotwords`, `beam_size=2`, hallucination filters (`no_speech_prob`, `avg_logprob`, `compression_ratio`), and phonetic repair from `rioplatense_kb.json`.
3. **Stage A — Deterministic Local Policy (0ms):** `canonicalize_rioplatense()` strips fillers/voseo/idioms and matches allowlisted Ryoku, Hyprland, Gentle Shell GPUI, Chrome/YouTube, time/date, and Open-Meteo weather commands immediately.
4. **Stage B — Semantic Voice Tier (~90–250ms TTFT):** Unmatched requests stream to local Ollama (`bolt-fast:latest`), which can answer directly in 1–2 sentences, emit `[TOOL: ...]` (re-validated by the allowlist), emit `[WEB: ...]` (fetched via Obscura/open feeds and summarized), or emit `[GS]` (delegated asynchronously to Gentle Shell with recent voice context).
5. **Streaming TTS (~650ms per sentence):** `SentenceBuffer` extracts completed prose sentences (skipping fenced code blocks) so Kokoro-82M (`em_alex`, `es-419`) starts speaking the first sentence while the rest of the reply is still streaming.

## Extending Adapters

Because every external dependency sits behind a `Protocol` in `daemon/src/omi/domain/ports.py`:
- **OpenAI Realtime / Gemini Live:** Implement `BrainPort` (or a full-duplex audio/brain adapter) under `daemon/src/omi/adapters/` without touching `plugin/omi/` or `omi/domain/`.
- **Custom Rioplatense vocabulary:** Create `~/.config/ryoku-omi/rioplatense_custom.json` with any subset of `whisper_hotwords`, `asr_phonetic_fixes`, `voseo_verb_map`, `idiom_replacements`, or `web_shortcuts`.
- **Native Blood daemon (future option):** The Unix socket JSONL contract (`$XDG_RUNTIME_DIR/ryoku-omi.sock`) decouples `plugin/omi/` completely from Python, allowing a future Blood daemon implementation using C FFI (`whisper.cpp` / `libonnxruntime`) to drop in behind the exact same Quickshell UI.
