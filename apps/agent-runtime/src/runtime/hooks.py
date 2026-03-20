from __future__ import annotations
from pydantic import BaseModel, Field
import logging
import time
from dataclasses import dataclass, field, replace
from typing import Any
from config.constant import CheckpointPhase
from schema.schemas import Request, SkillResponse, ToolApproval
from security.principal import Principal

logger = logging.getLogger(__name__)


class PendingToolCall(BaseModel):
    call_id: str
    name: str
    arguments: str


class LoopState(BaseModel):
    """Everything the agent loop needs to continue a run from where it stopped."""

    iteration: int = 0
    input_items: list[dict[str, Any]] = Field(default_factory=list)
    pending_calls: list[PendingToolCall] = Field(default_factory=list)
    in_flight_call_id: str | None = None
    awaiting_call_id: str | None = None


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    call_id: str
    iteration: int


@dataclass(frozen=True)
class ToolResult:
    output: str
    is_error: bool


@dataclass(frozen=True)
class ToolDecision:
    allowed: bool
    arguments: dict[str, Any] | None = None
    reason: str | None = None
    paused: bool = False

    @classmethod
    def allow(cls, arguments: dict[str, Any] | None = None) -> ToolDecision:
        return cls(allowed=True, arguments=arguments)

    @classmethod
    def deny(cls, reason: str) -> ToolDecision:
        return cls(allowed=False, reason=reason)

    @classmethod
    def pause(cls, reason: str) -> ToolDecision:
        return cls(allowed=False, reason=reason, paused=True)


class RunPaused(Exception):
    """The run stopped to wait for a human decision on a tool call."""

    def __init__(self, call: ToolCall, reason: str):
        super().__init__(reason)
        self.call = call
        self.reason = reason


@dataclass
class RunContext:
    request: Request
    principal: Principal
    model_type: str
    model_name: str
    hooks: HookRunner
    skill: SkillResponse | None = None
    allowed_tools: frozenset[str] = field(default_factory=frozenset)
    state: LoopState = field(default_factory=LoopState)
    approvals: dict[str, ToolApproval] = field(default_factory=dict)
    checkpoint_seq: int = 0
    elapsed_before: float = 0.0
    started_at: float = field(default_factory=time.monotonic)
    # Live tracing state. Kept off LoopState so it is never written to a checkpoint.
    trace_state: Any = None

    @property
    def run_id(self) -> int:
        return self.request.run_id

    @property
    def prompt(self) -> str:
        return self.request.prompt

    @property
    def elapsed_seconds(self) -> float:
        """Active run time across resumes; time spent paused is excluded."""
        return self.elapsed_before + time.monotonic() - self.started_at


class AgentHooks:
    """Lifecycle callbacks. Override only the methods a hook needs.

    on_run_start, on_skill_selected, on_checkpoint, before_tool and
    after_tool may raise or change the run; every other method is a
    notification and must not affect the outcome.
    """

    def on_run_queued(self, ctx: RunContext) -> None: ...

    def on_run_start(self, ctx: RunContext) -> None: ...

    def on_run_end(self, ctx: RunContext, output: str) -> None: ...

    def on_run_error(self, ctx: RunContext, error: Exception) -> None: ...

    def on_run_paused(self, ctx: RunContext, paused: RunPaused) -> None: ...

    def on_checkpoint(self, ctx: RunContext, phase: CheckpointPhase) -> None: ...

    def on_skill_selection_start(self, ctx: RunContext) -> None: ...

    def on_skill_selected(self, ctx: RunContext, skill: SkillResponse) -> None: ...

    def before_model(self, ctx: RunContext, iteration: int) -> None: ...

    def after_model(
        self,
        ctx: RunContext,
        iteration: int,
        tool_call_count: int,
        usage: dict[str, int] | None = None,
    ) -> None: ...

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        return ToolDecision.allow()

    def after_tool(
        self,
        ctx: RunContext,
        call: ToolCall,
        result: ToolResult,
    ) -> ToolResult:
        return result

    def on_tool_error(
        self,
        ctx: RunContext,
        call: ToolCall,
        error: Exception,
    ) -> None: ...


class HookRunner:
    def __init__(self, hooks: list[AgentHooks] | None = None):
        self.hooks = list[AgentHooks](hooks or [])

    def _notify(self, method: str, *args: Any) -> None:
        for hook in self.hooks:
            try:
                getattr(hook, method)(*args)
            except Exception:
                logger.exception(
                    "Hook %s.%s failed", type(hook).__name__, method
                )

    def on_run_queued(self, ctx: RunContext) -> None:
        self._notify("on_run_queued", ctx)

    def on_run_start(self, ctx: RunContext) -> None:
        for hook in self.hooks:
            hook.on_run_start(ctx)

    def on_run_end(self, ctx: RunContext, output: str) -> None:
        self._notify("on_run_end", ctx, output)

    def on_run_error(self, ctx: RunContext, error: Exception) -> None:
        self._notify("on_run_error", ctx, error)

    def on_run_paused(self, ctx: RunContext, paused: RunPaused) -> None:
        self._notify("on_run_paused", ctx, paused)

    def on_checkpoint(self, ctx: RunContext, phase: CheckpointPhase) -> None:
        # A failed save means the run cannot be recovered, so errors propagate.
        for hook in self.hooks:
            hook.on_checkpoint(ctx, phase)

    def on_skill_selection_start(self, ctx: RunContext) -> None:
        self._notify("on_skill_selection_start", ctx)

    def on_skill_selected(self, ctx: RunContext, skill: SkillResponse) -> None:
        # Not a plain notification: hooks may grant tools here, so errors propagate.
        for hook in self.hooks:
            hook.on_skill_selected(ctx, skill)

    def before_model(self, ctx: RunContext, iteration: int) -> None:
        self._notify("before_model", ctx, iteration)

    def after_model(
        self,
        ctx: RunContext,
        iteration: int,
        tool_call_count: int,
        usage: dict[str, int] | None = None,
    ) -> None:
        self._notify("after_model", ctx, iteration, tool_call_count, usage)

    def before_tool(
        self,
        ctx: RunContext,
        call: ToolCall,
    ) -> tuple[ToolCall, ToolDecision]:
        """Return the possibly rewritten call and the final decision."""
        for hook in self.hooks:
            decision = hook.before_tool(ctx, call)
            if not decision.allowed:
                return call, decision
            if decision.arguments is not None:
                call = replace(call, arguments=decision.arguments)
        return call, ToolDecision.allow()

    def after_tool(
        self,
        ctx: RunContext,
        call: ToolCall,
        result: ToolResult,
    ) -> ToolResult:
        for hook in self.hooks:
            result = hook.after_tool(ctx, call, result)
        return result

    def on_tool_error(
        self,
        ctx: RunContext,
        call: ToolCall,
        error: Exception,
    ) -> None:
        self._notify("on_tool_error", ctx, call, error)
