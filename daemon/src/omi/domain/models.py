"""Domain models for the Omi voice assistant."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class AssistantState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


@dataclass(slots=True)
class SessionInfo:
    id: str
    state: str
    title: str
    cwd: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class TranscriptEntry:
    role: str  # "user" | "assistant" | "system"
    text: str
    source: str = "voice"  # "voice" | "wake" | "text" | "tool" | "brain"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DesktopAction:
    kind: str
    argument: str = ""
    confirmation_text: str = ""


@dataclass(slots=True)
class ToolResult:
    handled: bool
    spoken_reply: str
    action_kind: str = ""
    ok: bool = True


@dataclass(slots=True)
class DaemonSnapshot:
    state: AssistantState = AssistantState.IDLE
    level: float = 0.0
    partial_reply: str = ""
    last_user_text: str = ""
    last_assistant_text: str = ""
    error_message: str = ""
    brain_mode: str = "rpc"
    selected_session_id: str | None = None
    speak_replies: bool = True
    hands_free: bool = True
    follow_up_active: bool = False
    ready: bool = False
    sessions: list[SessionInfo] = field(default_factory=list)
    history: list[TranscriptEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "level": round(self.level, 4),
            "partial_reply": self.partial_reply,
            "last_user_text": self.last_user_text,
            "last_assistant_text": self.last_assistant_text,
            "error_message": self.error_message,
            "brain_mode": self.brain_mode,
            "selected_session_id": self.selected_session_id,
            "speak_replies": self.speak_replies,
            "hands_free": self.hands_free,
            "follow_up_active": self.follow_up_active,
            "ready": self.ready,
            "sessions": [s.to_dict() for s in self.sessions],
            "history": [h.to_dict() for h in self.history[-12:]],
        }
