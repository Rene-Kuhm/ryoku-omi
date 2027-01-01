"""CLI entrypoints for omi-daemon and omi-ctl."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import socket
import sys
from pathlib import Path

from omi.adapters.audio_pipewire import PipeWireAudioCapture, PipeWireAudioPlayback
from omi.adapters.brain_gentle_shell import GentleShellBrain
from omi.adapters.brain_hybrid import HybridVoiceBrain, OllamaFastBrain
from omi.adapters.ipc_server import SocketEventBus, UnixIPCServer
from omi.adapters.stt_whisper import FasterWhisperSTT
from omi.adapters.tools_hyprland import HyprlandDesktopTools
from omi.adapters.tts_edge import EdgeNeuralTTS, FallbackTTS
from omi.adapters.tts_kokoro import KokoroTTS
from omi.adapters.tts_piper import PiperTTS
from omi.adapters.tts_supertonic import SupertonicTTS
from omi.adapters.weather_open_meteo import OpenMeteoWeather
from omi.adapters.web_obscura import ObscuraWebBrowser
from omi.config import OmiConfig
from omi.domain.models import AssistantState
from omi.domain.orchestrator import OmiOrchestrator
from omi.domain.ports import TTSPort


async def _run_daemon(cfg: OmiConfig) -> None:
    bus = SocketEventBus()
    loop = asyncio.get_running_loop()

    orchestrator_holder: list[OmiOrchestrator] = []

    def _on_bg_gs_reply(result_text: str) -> None:
        if not orchestrator_holder:
            return
        orch = orchestrator_holder[0]

        async def _announce() -> None:
            orch.snapshot.last_assistant_text = result_text
            await bus.publish(
                {"type": "transcript", "role": "assistant", "text": result_text, "source": "brain"}
            )
            if orch.snapshot.state == AssistantState.IDLE:
                await orch._speak_single(result_text)
                await orch._set_state(AssistantState.IDLE)

        loop.create_task(_announce())

    weather = OpenMeteoWeather()
    web_browser = ObscuraWebBrowser()
    tools = HyprlandDesktopTools(weather=weather)
    brain = HybridVoiceBrain(
        fast_brain=OllamaFastBrain(
            base_url=cfg.ollama_url,
            model=cfg.ollama_model,
        ),
        gentle_shell=GentleShellBrain(rpc_timeout_s=cfg.rpc_timeout_s),
        web_browser=web_browser,
        tools_executor=tools,
        on_background_reply=_on_bg_gs_reply,
    )
    piper_tts = PiperTTS(model_path=cfg.resolved_piper_model)
    if cfg.tts_backend == "kokoro":
        tts: TTSPort = FallbackTTS(
            primary=KokoroTTS(
                model_path=cfg.resolved_kokoro_model,
                voices_path=cfg.resolved_kokoro_voices,
                voice=cfg.kokoro_voice,
                language=cfg.language,
                speed=cfg.kokoro_speed,
            ),
            fallback=piper_tts,
        )
    elif cfg.tts_backend == "supertonic":
        tts = FallbackTTS(
            primary=SupertonicTTS(
                model=cfg.supertonic_model,
                voice=cfg.supertonic_voice,
                language=cfg.language,
                total_steps=cfg.supertonic_steps,
                speed=cfg.supertonic_speed,
                threads=cfg.supertonic_threads,
            ),
            fallback=piper_tts,
        )
    elif cfg.tts_backend == "edge":
        tts = FallbackTTS(
            primary=EdgeNeuralTTS(voice=cfg.edge_voice, rate=cfg.edge_rate),
            fallback=piper_tts,
        )
    else:
        tts = piper_tts
    orchestrator = OmiOrchestrator(
        audio_capture=PipeWireAudioCapture(
            sample_rate=cfg.sample_rate,
            speech_threshold=cfg.vad_speech_threshold,
            silence_threshold=cfg.vad_silence_threshold,
            silence_duration_s=cfg.silence_duration_s,
            max_record_s=cfg.max_record_s,
            max_wait_for_speech_s=cfg.max_wait_for_speech_s,
        ),
        audio_playback=PipeWireAudioPlayback(),
        stt=FasterWhisperSTT(
            model_size=cfg.whisper_model,
            compute_type=cfg.whisper_compute_type,
            cpu_threads=cfg.whisper_cpu_threads,
            cache_dir=cfg.resolved_whisper_cache,
        ),
        tts=tts,
        brain=brain,
        tools=tools,
        sink=bus,
        language=cfg.language,
        brain_mode=cfg.brain_mode,
        session_id=cfg.session_id,
        speak_replies=cfg.speak_replies,
        hands_free=cfg.hands_free,
        follow_up_s=cfg.follow_up_s,
    )
    orchestrator_holder.append(orchestrator)
    server = UnixIPCServer(
        socket_path=cfg.socket_path,
        orchestrator=orchestrator,
        bus=bus,
    )
    await server.start()
    await orchestrator.refresh_sessions()

    # Pre-warm STT & TTS models so turn 1 has zero cold-load latency, then start standby.
    async def _boot() -> None:
        await orchestrator.warmup()
        if cfg.hands_free:
            await orchestrator.start_background_standby()

    boot_task = asyncio.create_task(_boot())

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)

    try:
        await stop_event.wait()
    finally:
        boot_task.cancel()
        await orchestrator.shutdown()
        await server.close()
        os._exit(0)


def main_daemon() -> None:
    parser = argparse.ArgumentParser(description="Run the Ryoku Omi voice assistant daemon")
    parser.add_argument("--config", type=Path, default=None, help="Path to config.json")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = OmiConfig.load(args.config)
    asyncio.run(_run_daemon(cfg))


def _send_ipc(socket_path: Path, payload: dict, *, stream: bool = False) -> int:
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(str(socket_path))
    except OSError as exc:
        print(
            json.dumps({"ok": False, "error": f"daemon unavailable at {socket_path}: {exc}"}),
            flush=True,
        )
        return 1

    try:
        sock.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        reader = sock.makefile("r", encoding="utf-8", errors="replace")
        if stream:
            for line in reader:
                line = line.strip()
                if line:
                    print(line, flush=True)
            return 0
        line = reader.readline().strip()
        if line:
            print(line, flush=True)
        return 0
    except KeyboardInterrupt:
        return 0
    finally:
        sock.close()


def main_ctl() -> None:
    parser = argparse.ArgumentParser(description="Control and observe the Ryoku Omi daemon")
    parser.add_argument("--socket", type=Path, default=None, help="Override Unix socket path")
    sub = parser.add_subparsers(dest="command", required=True)

    for simple in ("status", "toggle", "listen", "stop", "cancel", "sessions", "events"):
        sub.add_parser(simple)

    send_p = sub.add_parser("send")
    send_p.add_argument("text", nargs="+", help="Text prompt to send directly")

    sess_p = sub.add_parser("set-session")
    sess_p.add_argument("session_id", help="Gentle Shell session ID (or 'auto')")

    mode_p = sub.add_parser("set-mode")
    mode_p.add_argument("mode", choices=["fast", "rpc", "new_tab"])

    speak_p = sub.add_parser("set-speak")
    speak_p.add_argument("enabled", choices=["on", "off"])

    hf_p = sub.add_parser("set-hands-free")
    hf_p.add_argument("enabled", choices=["on", "off"])

    voice_p = sub.add_parser("set-voice")
    voice_p.add_argument("voice", help="Voice preset (e.g. M1..M5 or F1..F5 for Supertonic)")

    args = parser.parse_args()
    cfg = OmiConfig.load()
    sock_path = args.socket or cfg.socket_path

    if args.command == "events":
        sys.exit(_send_ipc(sock_path, {"cmd": "subscribe"}, stream=True))
    if args.command == "send":
        sys.exit(_send_ipc(sock_path, {"cmd": "send", "text": " ".join(args.text)}))
    if args.command == "set-session":
        sid = None if args.session_id == "auto" else args.session_id
        sys.exit(_send_ipc(sock_path, {"cmd": "set_session", "session_id": sid}))
    if args.command == "set-mode":
        sys.exit(_send_ipc(sock_path, {"cmd": "set_mode", "mode": args.mode}))
    if args.command == "set-speak":
        sys.exit(_send_ipc(sock_path, {"cmd": "set_speak", "enabled": args.enabled == "on"}))
    if args.command == "set-hands-free":
        sys.exit(_send_ipc(sock_path, {"cmd": "set_hands_free", "enabled": args.enabled == "on"}))
    if args.command == "set-voice":
        sys.exit(_send_ipc(sock_path, {"cmd": "set_voice", "voice": args.voice}))

    sys.exit(_send_ipc(sock_path, {"cmd": args.command}))
