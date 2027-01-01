"""Runtime configuration for the Omi voice daemon."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def default_runtime_socket() -> Path:
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime_dir) / "ryoku-omi.sock"


def default_data_dir() -> Path:
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(data_home) / "ryoku-omi"


def default_config_path() -> Path:
    cfg_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(cfg_home) / "ryoku-omi" / "config.json"


@dataclass(slots=True)
class OmiConfig:
    socket_path: Path = field(default_factory=default_runtime_socket)
    data_dir: Path = field(default_factory=default_data_dir)
    language: str = "es"
    whisper_model: str = "small"
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = 12
    tts_backend: str = "kokoro"  # "kokoro" | "supertonic" | "edge" | "piper"
    kokoro_voice: str = "em_alex"
    kokoro_speed: float = 1.05
    supertonic_model: str = "supertonic-3"
    supertonic_voice: str = "M1"  # M1..M5 (male) | F1..F5 (female)
    supertonic_steps: int = 8
    supertonic_speed: float = 1.05
    supertonic_threads: int = 8
    edge_voice: str = "es-AR-TomasNeural"
    edge_rate: str = "+8%"
    piper_voice: str = "es_MX-ald-medium"
    piper_model_path: Path | None = None
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "bolt-fast:latest"
    brain_mode: str = "fast"  # "fast" | "rpc" | "new_tab"
    session_id: str | None = None
    speak_replies: bool = True
    hands_free: bool = True
    follow_up_s: float = 5.0
    sample_rate: int = 16000
    vad_speech_threshold: float = 0.5
    vad_silence_threshold: float = 0.35
    silence_duration_s: float = 0.65
    max_record_s: float = 25.0
    max_wait_for_speech_s: float = 7.0
    rpc_timeout_s: float = 180.0
    whisper_cache_dir: Path | None = None

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def resolved_whisper_cache(self) -> Path:
        return self.whisper_cache_dir or (self.models_dir / "whisper")

    @property
    def resolved_piper_model(self) -> Path:
        if self.piper_model_path is not None:
            return self.piper_model_path
        return self.models_dir / "piper" / f"{self.piper_voice}.onnx"

    @property
    def resolved_kokoro_model(self) -> Path:
        return self.models_dir / "kokoro" / "kokoro-v1.0.onnx"

    @property
    def resolved_kokoro_voices(self) -> Path:
        return self.models_dir / "kokoro" / "voices-v1.0.bin"

    @classmethod
    def load(cls, path: Path | None = None) -> OmiConfig:
        cfg = cls()
        cfg_file = path or default_config_path()
        if cfg_file.is_file():
            try:
                raw = json.loads(cfg_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raw = {}
            if isinstance(raw, dict):
                cls._apply_dict(cfg, raw)

        if env_sock := os.environ.get("OMI_SOCKET"):
            cfg.socket_path = Path(env_sock)
        if env_model := os.environ.get("OMI_WHISPER_MODEL"):
            cfg.whisper_model = env_model
        if env_tts := os.environ.get("OMI_TTS_BACKEND"):
            if env_tts in ("kokoro", "supertonic", "edge", "piper"):
                cfg.tts_backend = env_tts
        if env_kokoro_voice := os.environ.get("OMI_KOKORO_VOICE"):
            cfg.kokoro_voice = env_kokoro_voice
        if env_st_voice := os.environ.get("OMI_SUPERTONIC_VOICE"):
            cfg.supertonic_voice = env_st_voice
        if env_st_steps := os.environ.get("OMI_SUPERTONIC_STEPS"):
            if env_st_steps.isdigit():
                cfg.supertonic_steps = int(env_st_steps)
        if env_edge_voice := os.environ.get("OMI_EDGE_VOICE"):
            cfg.edge_voice = env_edge_voice
        if env_voice := os.environ.get("OMI_PIPER_VOICE"):
            cfg.piper_voice = env_voice
        if env_piper_path := os.environ.get("OMI_PIPER_MODEL_PATH"):
            cfg.piper_model_path = Path(env_piper_path)
        if env_mode := os.environ.get("OMI_BRAIN_MODE"):
            if env_mode in ("fast", "rpc", "new_tab"):
                cfg.brain_mode = env_mode
        if env_ollama := os.environ.get("OMI_OLLAMA_MODEL"):
            cfg.ollama_model = env_ollama
        if env_ollama_url := os.environ.get("OMI_OLLAMA_URL"):
            cfg.ollama_url = env_ollama_url
        if env_session := os.environ.get("OMI_SESSION_ID"):
            cfg.session_id = env_session
        if env_hf := os.environ.get("OMI_HANDS_FREE"):
            cfg.hands_free = env_hf.lower() in ("1", "true", "yes", "on")
        return cfg

    @staticmethod
    def _apply_dict(cfg: OmiConfig, raw: dict) -> None:
        if isinstance(raw.get("language"), str):
            cfg.language = raw["language"]
        if isinstance(raw.get("whisper_model"), str):
            cfg.whisper_model = raw["whisper_model"]
        if isinstance(raw.get("whisper_compute_type"), str):
            cfg.whisper_compute_type = raw["whisper_compute_type"]
        if isinstance(raw.get("whisper_cpu_threads"), int):
            cfg.whisper_cpu_threads = max(1, raw["whisper_cpu_threads"])
        if raw.get("tts_backend") in ("kokoro", "supertonic", "edge", "piper"):
            cfg.tts_backend = raw["tts_backend"]
        if isinstance(raw.get("kokoro_voice"), str) and raw["kokoro_voice"]:
            cfg.kokoro_voice = raw["kokoro_voice"]
        if isinstance(raw.get("kokoro_speed"), (int, float)):
            cfg.kokoro_speed = float(raw["kokoro_speed"])
        if isinstance(raw.get("supertonic_voice"), str) and raw["supertonic_voice"]:
            cfg.supertonic_voice = raw["supertonic_voice"]
        if isinstance(raw.get("supertonic_steps"), int):
            cfg.supertonic_steps = max(4, min(16, raw["supertonic_steps"]))
        if isinstance(raw.get("supertonic_speed"), (int, float)):
            cfg.supertonic_speed = float(raw["supertonic_speed"])
        if isinstance(raw.get("edge_voice"), str) and raw["edge_voice"]:
            cfg.edge_voice = raw["edge_voice"]
        if isinstance(raw.get("edge_rate"), str) and raw["edge_rate"]:
            cfg.edge_rate = raw["edge_rate"]
        if isinstance(raw.get("piper_voice"), str):
            cfg.piper_voice = raw["piper_voice"]
        if isinstance(raw.get("piper_model_path"), str):
            cfg.piper_model_path = Path(raw["piper_model_path"])
        if raw.get("brain_mode") in ("fast", "rpc", "new_tab"):
            cfg.brain_mode = raw["brain_mode"]
        if isinstance(raw.get("ollama_model"), str) and raw["ollama_model"]:
            cfg.ollama_model = raw["ollama_model"]
        if isinstance(raw.get("ollama_url"), str) and raw["ollama_url"]:
            cfg.ollama_url = raw["ollama_url"]
        if isinstance(raw.get("session_id"), str) and raw["session_id"]:
            cfg.session_id = raw["session_id"]
        if isinstance(raw.get("speak_replies"), bool):
            cfg.speak_replies = raw["speak_replies"]
        if isinstance(raw.get("hands_free"), bool):
            cfg.hands_free = raw["hands_free"]
        if isinstance(raw.get("follow_up_s"), (int, float)):
            cfg.follow_up_s = max(0.0, float(raw["follow_up_s"]))
        if isinstance(raw.get("silence_duration_s"), (int, float)):
            cfg.silence_duration_s = max(0.3, float(raw["silence_duration_s"]))
        if isinstance(raw.get("max_record_s"), (int, float)):
            cfg.max_record_s = float(raw["max_record_s"])
