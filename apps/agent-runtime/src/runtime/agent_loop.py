import json
import logging
from typing import Any

import anyio

from clients.llm_client import LLMClient
from clients.mcp_client import MCPCatalog, MCPToolResult
from config.constant import CheckpointPhase
from execution.retry import check_deadline
from runtime.hooks import PendingToolCall, RunContext, RunPaused, ToolCall, ToolResult

logger = logging.getLogger(__name__)


class AgentLoopLimitError(RuntimeError):
    """The model kept requesting tools after the configured iteration limit."""


class AgentLoop:
    def __init__(
        self,
        llm_client: LLMClient,
        mcp_client: MCPCatalog,
        max_iterations: int = 5,
    ):
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        self.llm_client = llm_client
        self.mcp_client = mcp_client
        self.max_iterations = max_iterations

    def complete_once(
        self,
        context: str,
        model_type: str,
        model_name: str,
    ) -> str:
        return self.llm_client.run_model(context, model_type, model_name)

    def run(self, context: str | None, run: RunContext) -> str:
        """Run the loop from run.state; a fresh run starts from `context`."""
        state = run.state
        if not state.input_items:
            if not context:
                raise ValueError("A fresh run requires an initial context")
            state.input_items.append({"role": "user", "content": context})

        model_tools = self._model_tools(run.allowed_tools)

        while True:
            if state.pending_calls:
                if state.iteration >= self.max_iterations:
                    break
                self._run_pending_calls(run)

            if state.iteration >= self.max_iterations:
                break

            check_deadline()
            run.hooks.on_checkpoint(run, CheckpointPhase.MODEL_PENDING)
            iteration = state.iteration + 1
            run.hooks.before_model(run, iteration)
            response = self.llm_client.create_response(
                state.input_items,
                run.model_type,
                run.model_name,
                tools=model_tools,
            )

            output_items = [self._to_input_item(item) for item in response.output]
            state.input_items.extend(output_items)
            state.pending_calls = [
                PendingToolCall(
                    call_id=item["call_id"],
                    name=item["name"],
                    arguments=item.get("arguments") or "{}",
                )
                for item in output_items
                if item.get("type") == "function_call"
            ]
            state.iteration = iteration
            run.hooks.after_model(
                run,
                iteration,
                len(state.pending_calls),
                self._model_usage(response),
            )

            if not state.pending_calls:
                if not response.output_text:
                    raise RuntimeError("Model returned neither a final answer nor a tool call")
                return response.output_text

            run.hooks.on_checkpoint(run, CheckpointPhase.TOOLS_PENDING)
            logger.info(
                "Executing %d MCP tool call(s) at iteration %d",
                len(state.pending_calls),
                iteration,
            )

        raise AgentLoopLimitError(
            f"Agent exceeded the maximum of {self.max_iterations} iterations"
        )

    def _model_tools(self, allowed_tools: frozenset[str]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description or tool.title or tool.name,
                "parameters": tool.input_schema,
            }
            for tool in anyio.run(self.mcp_client.list_tools)
            if tool.name in allowed_tools
        ]

    def _run_pending_calls(self, run: RunContext) -> None:
        state = run.state
        while state.pending_calls:
            pending = state.pending_calls[0]
            check_deadline()
            if state.in_flight_call_id == pending.call_id:
                logger.warning(
                    "Re-running tool %r (call %s): it was in flight when the run stopped "
                    "and may already have executed",
                    pending.name,
                    pending.call_id,
                )

            # Write-ahead record: saved before the tool's side effects happen.
            state.in_flight_call_id = pending.call_id
            run.hooks.on_checkpoint(run, CheckpointPhase.TOOL_STARTED)

            result = self._run_tool_call(run, pending)
            logger.info("tool_output: %s", result.output)

            state.input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": pending.call_id,
                    "output": result.output,
                }
            )
            state.pending_calls.pop(0)
            state.in_flight_call_id = None
            run.approvals.pop(pending.call_id, None)
            if state.pending_calls:
                run.hooks.on_checkpoint(run, CheckpointPhase.TOOLS_PENDING)

    def _run_tool_call(self, run: RunContext, pending: PendingToolCall) -> ToolResult:
        iteration = run.state.iteration
        try:
            arguments = json.loads(pending.arguments)
            if not isinstance(arguments, dict):
                raise ValueError("Tool arguments must be a JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            call = ToolCall(pending.name, {}, pending.call_id, iteration)
            return run.hooks.after_tool(
                run,
                call,
                self._error_result(
                    f"Invalid arguments for tool {pending.name!r}: {exc}"
                ),
            )

        call = ToolCall(pending.name, arguments, pending.call_id, iteration)
        call, decision = run.hooks.before_tool(run, call)
        if decision.paused:
            run.state.in_flight_call_id = None
            run.state.awaiting_call_id = call.call_id
            run.hooks.on_checkpoint(run, CheckpointPhase.AWAITING_APPROVAL)
            raise RunPaused(call, decision.reason or "Tool call requires approval")
        if not decision.allowed:
            return run.hooks.after_tool(
                run,
                call,
                self._error_result(decision.reason or "Tool call denied"),
            )

        try:
            mcp_result = anyio.run(
                self.mcp_client.call_tool,
                call.name,
                call.arguments,
            )
        except Exception as exc:
            run.hooks.on_tool_error(run, call, exc)
            raise

        result = ToolResult(
            output=self._serialize_tool_result(mcp_result),
            is_error=mcp_result.is_error,
        )
        return run.hooks.after_tool(run, call, result)

    @staticmethod
    def _model_usage(response: Any) -> dict[str, int]:
        usage = getattr(response, "usage", None)
        if usage is None:
            return {}
        return {
            name: value
            for name in ("input_tokens", "output_tokens", "total_tokens")
            if isinstance(value := getattr(usage, name, None), int)
        }

    @staticmethod
    def _to_input_item(item: Any) -> dict[str, Any]:
        """Convert an SDK output item into the JSON form the Responses API accepts."""
        if isinstance(item, dict):
            return item
        return item.model_dump(mode="json", exclude_unset=True, by_alias=True)

    @staticmethod
    def _error_result(message: str) -> ToolResult:
        return ToolResult(
            output=json.dumps({"is_error": True, "error": message}),
            is_error=True,
        )

    @staticmethod
    def _serialize_tool_result(result: MCPToolResult) -> str:
        return json.dumps(
            {
                "is_error": result.is_error,
                "structured_content": result.structured_content,
                "content": result.content,
            },
            default=str,
        )
