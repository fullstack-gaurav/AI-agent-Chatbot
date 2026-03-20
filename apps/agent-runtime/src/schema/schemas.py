from typing import Optional, List, Any
from pydantic import BaseModel, model_validator, Field
from util.models import resolve_model
from config.constant import EventType, StreamEventType
from datetime import datetime, timezone

class Response(BaseModel):
    user_id: int
    run_id: int
    status: str
    output: str
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    model_type: Optional[str] = None
    model_name: Optional[str] = None
    route: Optional[str] = None
    primary_skill: Optional[str] = None
    supporting_skills: list[str] = []
    pending_approval: Optional[dict[str, Any]] = None


class ToolApproval(BaseModel):
    call_id: str
    approved: bool
    arguments: Optional[dict[str, Any]] = None
    reason: Optional[str] = None


class Request(BaseModel):
    user_id: int
    run_id: int
    prompt: str
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    model_type: Optional[str] = None
    model_name: Optional[str] = None

    @model_validator(mode="after")
    def _check_model(self):
        resolve_model(self.model_type, self.model_name)
        return self



class SkillResponse(BaseModel):
    route: str
    primary_skill: str | None
    supporting_skills: List[str]
    reason: str
    required_inputs: List[str]
    missing_information: List[str]
    human_approval_required: bool
    confidence: float
    

class OrchestrationResult(BaseModel):
    output: str
    skill: SkillResponse


class RunEvent(BaseModel):
    run_id: int
    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


class StreamEvent(BaseModel):
    run_id: int
    event_type: StreamEventType
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )