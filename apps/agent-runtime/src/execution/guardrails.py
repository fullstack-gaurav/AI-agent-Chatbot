from collections.abc import Iterable, Mapping

from runtime.hooks import AgentHooks, RunContext, ToolCall, ToolDecision
from schema.schemas import SkillResponse

SKILL_TOOL_ALLOWLIST: dict[str, frozenset[str]] = {
    "Kubernetes": frozenset({"service_health"}),
    "UserProfile": frozenset({"personal_detail"}),
    "RunData": frozenset({"list_messages", "get_run_events", "get_run_checkpoint"}),
    "ModelUsage": frozenset({"list_recent_model_calls", "count_calls_by_agent"}),
    "Operations": frozenset({"latest_run_status", "recent_runs"}),
    "Risk": frozenset({"failed_runs", "paused_runs"}),
}


class GuardrailViolation(ValueError):
    """A request or tool call was rejected by a guardrail."""


class Guardrails:
    def __init__(
        self,
        skill_tools: Mapping[str, frozenset[str]] = SKILL_TOOL_ALLOWLIST,
        max_prompt_chars: int = 8000,
    ):
        self.skill_tools = skill_tools
        self.max_prompt_chars = max_prompt_chars

    def check_input(self, prompt: str) -> None:
        if not prompt.strip():
            raise GuardrailViolation("Prompt must not be empty")
        if len(prompt) > self.max_prompt_chars:
            raise GuardrailViolation(
                f"Prompt exceeds {self.max_prompt_chars} characters"
            )

    def allowed_tools(self, skills: Iterable[str]) -> frozenset[str]:
        """Return the union of tools permitted by the selected skills."""
        allowed: set[str] = set()
        for skill in skills:
            allowed |= self.skill_tools.get(skill, frozenset())
        return frozenset(allowed)


class GuardrailHook(AgentHooks):
    def __init__(self, guardrails: Guardrails) -> None:
        self.guardrails = guardrails

    def on_run_start(self, ctx: RunContext) -> None:
        self.guardrails.check_input(ctx.prompt)

    def on_skill_selected(self, ctx: RunContext, skill: SkillResponse) -> None:
        ctx.allowed_tools = self.guardrails.allowed_tools(
            name for name in [skill.primary_skill, *skill.supporting_skills] if name
        )

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        if call.name not in ctx.allowed_tools:
            return ToolDecision.deny(
                f"Tool {call.name!r} is not permitted for the selected skills"
            )
        return ToolDecision.allow()
