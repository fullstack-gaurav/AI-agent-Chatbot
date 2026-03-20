from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException
from starlette.requests import Request as HTTPRequest

from orchestration.checkpoints import CheckpointError
from schema.schemas import Request, Response, ToolApproval
from service.agentrun_service import (
    AgentRunService,
    AgentStreamingService,
    RunNotFoundError,
)
from service.dependencies import ApplicationDependencies
from execution.guardrails import GuardrailViolation
from execution.retry import RunTimeoutError
from security.authorization import AuthorizationError, require_permission
from security.principal import Principal
from runtime.events import (
    EventStore,
    RunEvent,
)
import logging
from fastapi.responses import StreamingResponse


agent_router = APIRouter(tags=["Agent Run"])
logger = logging.getLogger(__name__)

def get_dependencies(request: HTTPRequest) -> ApplicationDependencies:
    return request.app.state.dependencies


def get_agent_run_service(
    dependencies: ApplicationDependencies = Depends(get_dependencies),
) -> AgentRunService:
    return dependencies.agent_run_service


def get_event_store(
    dependencies: ApplicationDependencies = Depends(get_dependencies),
) -> EventStore:
    return dependencies.event_store


def get_agent_streaming_service(
    dependencies: ApplicationDependencies = Depends(get_dependencies),
) -> AgentStreamingService:
    return dependencies.agent_streaming_service



def _call_run_service[T](operation: Callable[[], T]) -> T:
    try:
        return operation()
    except GuardrailViolation as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CheckpointError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RunTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


#  -------------------------------- API endpoints --------------------------------
@agent_router.post("/run", response_model=Response)
def run(
    request: Request,
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.create")),
):
    return _call_run_service(lambda: service.run(request, principal))


@agent_router.post("/v1/runs/{run_id}/resume", response_model=Response)
def resume_run(
    run_id: int,
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.resume")),
):
    return _call_run_service(lambda: service.resume(run_id, principal))


@agent_router.post("/v1/runs/{run_id}/approve", response_model=Response)
def approve_tool_call(
    run_id: int,
    approval: ToolApproval,
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.tool.approve")),
):
    return _call_run_service(lambda: service.resume(run_id, principal, approval))


@agent_router.get("/run-status/{run_id}", response_model=RunEvent)
def run_status(
    run_id: int,
    event_store: EventStore = Depends(get_event_store),
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.read")),
):
    _call_run_service(lambda: service.authorize_run_access(run_id, principal))
    event = event_store.latest(run_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return event


@agent_router.get("/v1/runs/{run_id}/events", response_model=list[RunEvent])
def run_events(
    run_id: int,
    event_store: EventStore = Depends(get_event_store),
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.read")),
):
    _call_run_service(lambda: service.authorize_run_access(run_id, principal))
    events = event_store.list(run_id)
    if not events:
        raise HTTPException(status_code=404, detail="Run not found")
    return events

@agent_router.get("/v1/runs/{run_id}/cancel")
async def run_cancel(
    run_id: int,
    service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.cancel")),
):
    _call_run_service(lambda: service.authorize_run_access(run_id, principal))
    return {"run_id": run_id, "Status": "cancel"}


@agent_router.get("/stream/run-events/{run_id}")
async def stream_run_events(
    run_id: int,
    request: HTTPRequest,
    service: AgentStreamingService = Depends(get_agent_streaming_service),
    run_service: AgentRunService = Depends(get_agent_run_service),
    principal: Principal = Depends(require_permission("agent.run.read")),
): 
    _call_run_service(lambda: run_service.authorize_run_access(run_id, principal))
    return StreamingResponse(
        service.event_generator(request, run_id),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )
