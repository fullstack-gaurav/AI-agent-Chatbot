from util.models import resolve_model
from config.db_connection import db_connect
from runtime.agent_orchestrator import AgentOrchestrator
from runtime.context_builder import ContextBuilder
from schema.schemas import OrchestrationResult, Request, Response, ToolApproval
import logging
from collections.abc import Callable
from orchestration.checkpoints import CheckpointError, CheckpointStore
from runtime.events import StreamManager
from runtime.hooks import HookRunner, RunContext, RunPaused
from security.authorization import AuthorizationError, require_owner
from security.principal import Principal
from config.constant import CheckpointPhase, EventType, StreamEventType
from execution.retry import RunTimeoutError, run_deadline
import json
import asyncio
import time
from collections.abc import AsyncIterator

from starlette.requests import Request as HTTPRequest

logger = logging.getLogger(__name__)


AWAITING_APPROVAL_STATUS = "awaiting_approval"


class RunNotFoundError(LookupError):
    """No checkpoint exists for the requested run."""


class AgentRunService:
    def __init__(
        self,
        context_builder: ContextBuilder,
        agent_orchestrator: AgentOrchestrator,
        hooks: HookRunner,
        checkpoint_store: CheckpointStore,
        run_timeout: float = 120.0,
    ):
        self.context_builder = context_builder
        self.agent_orchestrator = agent_orchestrator
        self.hooks = hooks
        self.checkpoint_store = checkpoint_store
        self.run_timeout = run_timeout

    def run(self, request: Request, principal: Principal) -> Response:
        self._require_request_owner(request, principal)
        model_type, model_name = resolve_model(request.model_type, request.model_name)
        run = RunContext(
            request=request,
            principal=principal,
            model_type=model_type,
            model_name=model_name,
            hooks=self.hooks,
            # run_id can be reused, so continue its checkpoint sequence.
            checkpoint_seq=self.checkpoint_store.latest_seq(request.run_id),
        )

        def start() -> OrchestrationResult:
            self._save_request(request)
            context = self.context_builder.build(request)
            return self.agent_orchestrator.run(request, context, run)

        self.hooks.on_run_queued(run)
        return self._execute(run, start)

    def resume(
        self,
        run_id: int,
        principal: Principal,
        approval: ToolApproval | None = None,
    ) -> Response:
        checkpoint = self.checkpoint_store.latest(run_id)
        if checkpoint is None:
            raise RunNotFoundError(f"Run {run_id} has no checkpoint")
        require_owner(principal, checkpoint.principal)
        if checkpoint.phase == CheckpointPhase.COMPLETED:
            raise CheckpointError(f"Run {run_id} is already completed")
        if not checkpoint.resumable:
            raise CheckpointError(
                f"Run {run_id} stopped before skill selection; start a new run"
            )

        awaiting_call_id = checkpoint.state.awaiting_call_id
        if checkpoint.phase == CheckpointPhase.AWAITING_APPROVAL:
            if approval is None:
                raise CheckpointError(
                    f"Run {run_id} is waiting for approval of call {awaiting_call_id}"
                )
            if approval.call_id != awaiting_call_id:
                raise CheckpointError(
                    f"Run {run_id} is waiting for call {awaiting_call_id}, "
                    f"not {approval.call_id}"
                )
        elif approval is not None:
            raise CheckpointError(f"Run {run_id} is not waiting for approval")

        state = checkpoint.state
        state.awaiting_call_id = None
        run = RunContext(
            request=checkpoint.request,
            principal=principal,
            model_type=checkpoint.model_type,
            model_name=checkpoint.model_name,
            hooks=self.hooks,
            skill=checkpoint.skill,
            allowed_tools=frozenset(checkpoint.allowed_tools),
            state=state,
            approvals={approval.call_id: approval} if approval else {},
            checkpoint_seq=checkpoint.seq,
            elapsed_before=checkpoint.elapsed_seconds,
        )
        logger.info(
            "Resuming run %s from checkpoint %s (%s)",
            run_id,
            checkpoint.seq,
            checkpoint.phase,
        )
        return self._execute(run, lambda: self.agent_orchestrator.resume(run))

    def authorize_run_access(self, run_id: int, principal: Principal) -> None:
        checkpoint = self.checkpoint_store.latest(run_id)
        if checkpoint is None:
            raise RunNotFoundError(f"Run {run_id} has no checkpoint")
        require_owner(principal, checkpoint.principal)

    @staticmethod
    def _require_request_owner(request: Request, principal: Principal) -> None:
        if request.user_id != principal.user_id:
            raise AuthorizationError("Request user_id does not match authenticated user")

    def _execute(
        self,
        run: RunContext,
        work: Callable[[], OrchestrationResult],
    ) -> Response:
        try:
            self.hooks.on_run_start(run)
            remaining = self.run_timeout - run.elapsed_before
            if remaining <= 0:
                raise RunTimeoutError("Run has no time budget left")
            with run_deadline(remaining):
                result = work()

            response = self._build_response(run, EventType.COMPLETED.value, result.output)
            self._save_response(response)
            self.hooks.on_run_end(run, result.output)
            return response
        except RunPaused as paused:
            self.hooks.on_run_paused(run, paused)
            return self._build_response(
                run,
                AWAITING_APPROVAL_STATUS,
                "",
                pending_approval={
                    "call_id": paused.call.call_id,
                    "tool": paused.call.name,
                    "arguments": paused.call.arguments,
                    "reason": paused.reason,
                },
            )
        except Exception as exc:
            self.hooks.on_run_error(run, exc)
            raise

    @staticmethod
    def _build_response(
        run: RunContext,
        status: str,
        output: str,
        pending_approval: dict | None = None,
    ) -> Response:
        request = run.request
        skill = run.skill
        return Response(
            user_id=request.user_id,
            run_id=request.run_id,
            status=status,
            output=output,
            agent_id=request.agent_id,
            agent_name=request.agent_name,
            model_type=run.model_type,
            model_name=run.model_name,
            route=skill.route if skill else None,
            primary_skill=skill.primary_skill if skill else None,
            supporting_skills=skill.supporting_skills if skill else [],
            pending_approval=pending_approval,
        )

    def _save_request(self, request: Request) -> None:
        with db_connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_message (run_id, user_id, request, agent_id, agent_name)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    request.run_id,
                    request.user_id,
                    request.prompt,
                    request.agent_id,
                    request.agent_name,
                ),
            )

    def _save_response(self, response: Response) -> None:
        pass



class AgentStreamingService:
    def __init__(
        self,
        stream_manager: StreamManager,
        heartbeat_interval: float = 15.0,
    ):
        self.stream_manager = stream_manager
        self.heartbeat_interval = heartbeat_interval

    async def event_generator(
        self,
        request: HTTPRequest,
        run_id: int,
    ) -> AsyncIterator[str]:
        subscriber = self.stream_manager.subscribe(run_id)
        last_heartbeat = time.monotonic()
        terminal_events = {
            StreamEventType.RUN_COMPLETED,
            StreamEventType.RUN_FAILED,
            StreamEventType.RUN_PAUSED,
        }

        try:
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(
                        subscriber.queue.get(),
                        timeout=1.0,
                    )
                except TimeoutError:
                    now = time.monotonic()
                    if now - last_heartbeat >= self.heartbeat_interval:
                        yield json.dumps(
                            {"type": "heartbeat", "run_id": run_id}
                        ) + "\n"
                        last_heartbeat = now
                    continue

                yield event.model_dump_json() + "\n"
                if event.event_type in terminal_events:
                    return
        finally:
            self.stream_manager.unsubscribe(run_id, subscriber)
