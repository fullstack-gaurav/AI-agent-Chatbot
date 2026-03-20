from __future__ import annotations

import asyncio
from dataclasses import dataclass
from threading import Lock
from typing import Any
from psycopg.types.json import Jsonb
from config.db_connection import db_connect
from schema.schemas import RunEvent, SkillResponse, StreamEvent
from config.constant import EventType, StreamEventType
from runtime.hooks import (
    AgentHooks,
    RunContext,
    RunPaused,
    ToolCall,
    ToolDecision,
    ToolResult,
)

@dataclass
class EventSubscriber:
    queue: asyncio.Queue[StreamEvent]
    loop: asyncio.AbstractEventLoop


class StreamManager:

    def __init__(self) -> None:
        self._subscribers: dict[int, list[EventSubscriber]] = {}
        self._lock = Lock()

    def subscribe(self, run_id: int) -> EventSubscriber:
        subscriber = EventSubscriber(
            queue=asyncio.Queue(),
            loop=asyncio.get_running_loop(),
        )
        with self._lock:
            self._subscribers.setdefault(run_id, []).append(subscriber)
        return subscriber

    def unsubscribe(self, run_id: int, subscriber: EventSubscriber) -> None:
        with self._lock:
            subscribers = self._subscribers.get(run_id)
            if not subscribers:
                return
            subscribers.remove(subscriber)
            if not subscribers:
                self._subscribers.pop(run_id, None)

    def publish(
        self,
        run_id: int,
        event_type: StreamEventType,
        payload: dict[str, Any] | None = None,
    ) -> StreamEvent:
        event = StreamEvent(
            run_id=run_id,
            event_type=event_type,
            payload=payload or {},
        )
        with self._lock:
            subscribers = tuple[EventSubscriber, ...](self._subscribers.get(event.run_id, ()))

        for subscriber in subscribers:
            subscriber.loop.call_soon_threadsafe(
                subscriber.queue.put_nowait,
                event,
            )
        return event


@dataclass(frozen=True)
class RunEventEmitter:
    run_id: int
    stream_manager: StreamManager

    def emit(
        self,
        event_type: StreamEventType,
        payload: dict[str, Any] | None = None,
    ) -> StreamEvent:
        return self.stream_manager.publish(self.run_id, event_type, payload)


class RunEventPublisher:
    def __init__(self, stream_manager: StreamManager) -> None:
        self.stream_manager = stream_manager

    def for_run(self, run_id: int) -> RunEventEmitter:
        return RunEventEmitter(run_id, self.stream_manager)


class StreamingHook(AgentHooks):
    def __init__(self, publisher: RunEventPublisher) -> None:
        self.publisher = publisher

    def _emit(
        self,
        ctx: RunContext,
        event_type: StreamEventType,
        payload: dict[str, Any] | None = None,
    ) -> None:
        self.publisher.for_run(ctx.run_id).emit(event_type, payload)

    @staticmethod
    def _tool_payload(call: ToolCall) -> dict[str, Any]:
        return {
            "iteration": call.iteration,
            "tool": call.name,
            "call_id": call.call_id,
        }

    def on_run_queued(self, ctx: RunContext) -> None:
        self._emit(ctx, StreamEventType.RUN_QUEUED)

    def on_run_start(self, ctx: RunContext) -> None:
        self._emit(ctx, StreamEventType.RUN_STARTED)

    def on_run_end(self, ctx: RunContext, output: str) -> None:
        self._emit(
            ctx,
            StreamEventType.RUN_COMPLETED,
            {
                "route": ctx.skill.route if ctx.skill else None,
                "primary_skill": ctx.skill.primary_skill if ctx.skill else None,
            },
        )

    def on_run_error(self, ctx: RunContext, error: Exception) -> None:
        self._emit(
            ctx,
            StreamEventType.RUN_FAILED,
            {"error_type": type(error).__name__},
        )

    def on_run_paused(self, ctx: RunContext, paused: RunPaused) -> None:
        self._emit(
            ctx,
            StreamEventType.RUN_PAUSED,
            {**self._tool_payload(paused.call), "reason": paused.reason},
        )

    def on_skill_selection_start(self, ctx: RunContext) -> None:
        self._emit(ctx, StreamEventType.SKILL_SELECTION_STARTED)

    def on_skill_selected(self, ctx: RunContext, skill: SkillResponse) -> None:
        self._emit(
            ctx,
            StreamEventType.SKILL_SELECTED,
            {
                "route": skill.route,
                "primary_skill": skill.primary_skill,
                "supporting_skills": skill.supporting_skills,
            },
        )

    def before_model(self, ctx: RunContext, iteration: int) -> None:
        self._emit(
            ctx,
            StreamEventType.MODEL_STARTED,
            {"iteration": iteration, "model": ctx.model_name},
        )

    def after_model(
        self,
        ctx: RunContext,
        iteration: int,
        tool_call_count: int,
        usage: dict[str, int] | None = None,
    ) -> None:
        self._emit(
            ctx,
            StreamEventType.MODEL_COMPLETED,
            {
                "iteration": iteration,
                "model": ctx.model_name,
                "tool_call_count": tool_call_count,
            },
        )

    def before_tool(self, ctx: RunContext, call: ToolCall) -> ToolDecision:
        self._emit(ctx, StreamEventType.TOOL_STARTED, self._tool_payload(call))
        return ToolDecision.allow()

    def after_tool(
        self,
        ctx: RunContext,
        call: ToolCall,
        result: ToolResult,
    ) -> ToolResult:
        event_type = (
            StreamEventType.TOOL_FAILED
            if result.is_error
            else StreamEventType.TOOL_COMPLETED
        )
        self._emit(ctx, event_type, self._tool_payload(call))
        return result

    def on_tool_error(
        self,
        ctx: RunContext,
        call: ToolCall,
        error: Exception,
    ) -> None:
        self._emit(
            ctx,
            StreamEventType.TOOL_FAILED,
            {**self._tool_payload(call), "error_type": type(error).__name__},
        )



class EventStore:
    def save(
        self,
        run_id: int,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
    ) -> RunEvent:
        with db_connect() as conn:
            row = conn.execute(
                """
                INSERT INTO agentrun_events (run_id, event_type, payload)
                VALUES (%s, %s, %s)
                RETURNING id, run_id, event_type, payload, created_at
                """,
                (run_id, event_type.value, Jsonb(payload or {})),
            ).fetchone()

        return RunEvent.model_validate(row)

    def list(self, run_id: int) -> list[RunEvent]:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT id, run_id, event_type, payload, created_at
                FROM agentrun_events
                WHERE run_id = %s
                ORDER BY id ASC
                """,
                (run_id,),
            ).fetchall()
        return [RunEvent.model_validate(row) for row in rows]

    def list_after(self, run_id: int, event_id: int) -> list[RunEvent]:
        """Return events created after event_id, preserving insertion order."""
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT id, run_id, event_type, payload, created_at
                FROM agentrun_events
                WHERE run_id = %s AND id > %s
                ORDER BY id ASC
                """,
                (run_id, event_id),
            ).fetchall()
        return [RunEvent.model_validate(row) for row in rows]

    def latest(self, run_id: int) -> RunEvent | None:
        with db_connect() as conn:
            row = conn.execute(
                """
                SELECT id, run_id, event_type, payload, created_at
                FROM agentrun_events
                WHERE run_id = %s
                ORDER BY id DESC
                LIMIT 1
                """,
                (run_id,),
            ).fetchone()
        return RunEvent.model_validate(row) if row else None
