"""OpenTelemetry tracing for agent runs.

Spans cover the HTTP request (FastAPI instrumentation), the run, skill
selection, each model turn and each tool call. They record model name, token
counts, retry counts and error types. Prompts, model output and tool results
are never recorded.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from opentelemetry import trace
from opentelemetry.context import attach, detach
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.trace import Span, Status, StatusCode

from execution.retry import RetryStats, begin_retry_count
from runtime.hooks import AgentHooks, RunContext, RunPaused, ToolCall, ToolDecision, ToolResult
from schema.schemas import SkillResponse

_provider: TracerProvider | None = None


def setup_tracing() -> None:
    """Configure the process-wide tracer. Safe to call once at startup."""
    global _provider
    if os.environ.get("OTEL_SDK_DISABLED", "").lower() == "true" or _provider is not None:
        return

    provider = TracerProvider(
        resource=Resource.create({"service.name": "agent-runtime"})
    )
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=_traces_endpoint(endpoint)))
        )
    else:
        # Immediate export, so spans show up in the service logs without a collector.
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _provider = provider


def shutdown_tracing() -> None:
    if _provider is not None:
        _provider.shutdown()


def _traces_endpoint(endpoint: str) -> str:
    endpoint = endpoint.rstrip("/")
    if endpoint.endswith("/v1/traces"):
        return endpoint
    return endpoint + "/v1/traces"


@dataclass
class RunTrace:
    run_span: Span | None = None
    run_token: object | None = None
    spans: dict[str, Span] = field(default_factory=dict)
    retry_stats: dict[str, RetryStats] = field(default_factory=dict)


class TracingHook(AgentHooks):
    def __init__(self, tracer: trace.Tracer | None = None) -> None:
        self.tracer = tracer or trace.get_tracer("agent-runtime")

    def on_run_start(self, ctx: RunContext) -> None:
        state = self._state(ctx)
        span = self.tracer.start_span(
            "agent.run",
            attributes={
                "run.id": ctx.run_id,
                "user.id": ctx.request.user_id,
                "gen_ai.request.model": ctx.model_name,
                "agent.resumed": ctx.checkpoint_seq > 0,
            },
        )
        state.run_span = span
        state.run_token = attach(trace.set_span_in_context(span))

    def on_run_end(self, ctx: RunContext, output: str) -> None:
        state = self._state(ctx)
        try:
            if state.run_span is not None:
                state.run_span.set_attribute("agent.output_chars", len(output))
                state.run_span.set_status(Status(StatusCode.OK))
        finally:
            self._finish_run(state)

    def on_run_error(self, ctx: RunContext, error: Exception) -> None:
        state = self._state(ctx)
        try:
            for key in list(state.spans):
                self._end(state, key, error=error)
            if state.run_span is not None:
                self._mark_error(state.run_span, error)
        finally:
            self._finish_run(state)

    def on_run_paused(self, ctx: RunContext, paused: RunPaused) -> None:
        state = self._state(ctx)
        try:
            span = state.spans.get(paused.call.call_id)
            if span is not None:
                span.set_attribute("agent.tool.paused", True)
                self._end(state, paused.call.call_id)
            if state.run_span is not None:
                state.run_span.set_attribute("agent.paused", True)
                state.run_span.set_status(Status(StatusCode.OK))
        finally:
            self._finish_run(state)

    def on_skill_selection_start(self, ctx: RunContext) -> None:
        self._start(ctx, "skill", "agent.skill_selection")

    def on_skill_selected(self, ctx: RunContext, skill: SkillResponse) -> None:
        state = self._state(ctx)
        span = state.spans.get("skill")
        if span is not None:
            span.set_attribute("agent.skill.route", skill.route)
            span.set_attribute("agent.skill.name", skill.primary_skill or "")
        self._end(state, "skill")

    def before_model(self, ctx: RunContext, iteration: int) -> None:
        self._start(
            ctx,
            "model",
            "agent.model",
            {
                "gen_ai.operation.name": "chat",
                "gen_ai.request.model": ctx.model_name,
                "agent.iteration": iteration,
            },
        )

    def after_model(
        self,
        ctx: RunContext,
        iteration: int,
        tool_call_count: int,
        usage: dict[str, int] | None = None,
    ) -> None:
        state = self._state(ctx)
        span = state.spans.get("model")
        if span is not None:
            span.set_attribute("agent.tool_call_count", tool_call_count)
            for name, value in (usage or {}).items():
                span.set_attribute(f"gen_ai.usage.{name}", value)
        self._end(state, "model")

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        self._start(
            ctx,
            call.call_id,
            "agent.tool",
            {"gen_ai.tool.name": call.name, "agent.iteration": call.iteration},
        )
        return ToolDecision.allow()

    def after_tool(
        self,
        ctx: RunContext,
        call: ToolCall,
        result: ToolResult,
    ) -> ToolResult:
        state = self._state(ctx)
        span = state.spans.get(call.call_id)
        if span is not None:
            span.set_attribute("agent.tool.is_error", result.is_error)
            if result.is_error:
                span.set_status(Status(StatusCode.ERROR))
        self._end(state, call.call_id)
        return result

    def on_tool_error(
        self,
        ctx: RunContext,
        call: ToolCall,
        error: Exception,
    ) -> None:
        self._end(self._state(ctx), call.call_id, error=error)

    def _start(
        self,
        ctx: RunContext,
        key: str,
        name: str,
        attributes: dict | None = None,
    ) -> None:
        state = self._state(ctx)
        state.retry_stats[key] = begin_retry_count()
        state.spans[key] = self.tracer.start_span(name, attributes=attributes or {})

    def _end(self, state: RunTrace, key: str, error: Exception | None = None) -> None:
        span = state.spans.pop(key, None)
        stats = state.retry_stats.pop(key, None)
        if span is None:
            return
        if stats is not None:
            span.set_attribute("agent.retry_count", stats.count)
        if error is not None:
            self._mark_error(span, error)
        span.end()

    def _finish_run(self, state: RunTrace) -> None:
        if state.run_span is not None:
            state.run_span.end()
            state.run_span = None
        if state.run_token is not None:
            detach(state.run_token)
            state.run_token = None

    @staticmethod
    def _mark_error(span: Span, error: Exception) -> None:
        span.set_attribute("error.type", type(error).__name__)
        span.set_status(Status(StatusCode.ERROR, type(error).__name__))

    @staticmethod
    def _state(ctx: RunContext) -> RunTrace:
        if not isinstance(ctx.trace_state, RunTrace):
            ctx.trace_state = RunTrace()
        return ctx.trace_state
