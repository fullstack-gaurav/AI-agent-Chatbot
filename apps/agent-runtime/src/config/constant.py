from pathlib import Path
from enum import StrEnum

DEFAULT_MODEL_NAME = "gpt-5.5"
DEFAULT_MODEL_TYPE = "GPT"

ALLOWED_MODELS = {
    "GPT": [DEFAULT_MODEL_NAME],
}

_APP_ROOT = Path(__file__).resolve().parents[2]
SKILL_REPOSITORY = {
    "Kubernetes": _APP_ROOT / "resources" / "Kubernetes.md",
    "UserProfile": _APP_ROOT / "resources" / "UserProfile.md",
    "RunData": _APP_ROOT / "resources" / "RunData.md",
    "ModelUsage": _APP_ROOT / "resources" / "ModelUsage.md",
    "Operations": _APP_ROOT / "resources" / "Operations.md",
    "Risk": _APP_ROOT / "resources" / "Risk.md",
}


class EventType(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StreamEventType(StrEnum):
    RUN_QUEUED = "run.queued"
    RUN_STARTED = "run.started"
    SKILL_SELECTION_STARTED = "skill.selection_started"
    SKILL_SELECTED = "skill.selected"
    MODEL_STARTED = "model.started"
    MODEL_COMPLETED = "model.completed"
    TOOL_STARTED = "tool.started"
    TOOL_COMPLETED = "tool.completed"
    TOOL_FAILED = "tool.failed"
    RUN_PAUSED = "run.paused"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"


class CheckpointPhase(StrEnum):
    MODEL_PENDING = "model_pending"
    TOOLS_PENDING = "tools_pending"
    TOOL_STARTED = "tool_started"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
