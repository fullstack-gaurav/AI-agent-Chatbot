from runtime.hooks import AgentHooks, RunContext, ToolCall, ToolDecision


class ApprovalHook(AgentHooks):
    """Pause tool calls that need a human decision, then apply that decision."""

    def __init__(self, tools_requiring_approval: frozenset[str] = frozenset()):
        self.tools_requiring_approval = tools_requiring_approval

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        approval = ctx.approvals.get(call.call_id)
        if approval is not None:
            if not approval.approved:
                return ToolDecision.deny(
                    approval.reason or "Tool call rejected by the user"
                )
            return ToolDecision.allow(approval.arguments)

        if self._requires_approval(ctx, call):
            return ToolDecision.pause(f"Tool {call.name!r} requires human approval")
        return ToolDecision.allow()

    def _requires_approval(self, ctx: RunContext, call: ToolCall) -> bool:
        skill_requires = ctx.skill is not None and ctx.skill.human_approval_required
        return skill_requires or call.name in self.tools_requiring_approval
