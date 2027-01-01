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
    kokoro_voice: str = "em_alex"
    kokoro_lang: str = "es-419"
    kokoro_speed: float = 1.05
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
        if env_kokoro_voice := os.environ.get("OMI_KOKORO_VOICE"):
            cfg.kokoro_voice = env_kokoro_voice
        if env_kokoro_lang := os.environ.get("OMI_KOKORO_LANG"):
            cfg.kokoro_lang = env_kokoro_lang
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
        if isinstance(raw.get("kokoro_voice"), str) and raw["kokoro_voice"]:
            cfg.kokoro_voice = raw["kokoro_voice"]
        if isinstance(raw.get("kokoro_lang"), str) and raw["kokoro_lang"]:
            cfg.kokoro_lang = raw["kokoro_lang"]
        if isinstance(raw.get("kokoro_speed"), (int, float)):
            cfg.kokoro_speed = float(raw["kokoro_speed"])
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
