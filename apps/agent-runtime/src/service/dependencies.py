"""Application composition root for the agent-runtime service.

This module is the only place that wires infrastructure and runtime objects
together. Routes depend on the ready-to-use services, rather than knowing how
their internal collaborators are constructed.
"""

from dataclasses import dataclass

from clients.llm_client import LLMClient
from clients.mcp_client import MCPClient
from config.config import MCP_GATEWAY_URL
from execution.guardrails import GuardrailHook, Guardrails
from execution.permissions import ApprovalHook
from security.authorization import RBACPermissionHook
from orchestration.checkpoints import CheckpointHook, CheckpointStore
from runtime.agent_loop import AgentLoop
from runtime.agent_orchestrator import AgentOrchestrator
from runtime.context_builder import ContextBuilder
from runtime.events import EventStore, RunEventPublisher, StreamManager, StreamingHook
from runtime.hooks import HookRunner
from runtime.skill_loader import SkillLoader
from observability.tracing import TracingHook
from service.agentrun_service import AgentRunService, AgentStreamingService


@dataclass(frozen=True)
class ApplicationDependencies:
    """Long-lived objects shared by the HTTP application."""

    agent_run_service: AgentRunService
    agent_streaming_service: AgentStreamingService
    event_store: EventStore


def build_application_dependencies() -> ApplicationDependencies:
    """Build the dependency graph once during application startup.

    Graph:
        AgentRunService
        ├── ContextBuilder
        ├── AgentOrchestrator
        │   ├── SkillLoader
        │   └── AgentLoop
        │       ├── LLMClient
        │       └── MCPClient → platform MCP gateway
        ├── CheckpointStore
        └── HookRunner
            ├── TracingHook → OpenTelemetry
            ├── StreamingHook → RunEventPublisher → StreamManager
            ├── GuardrailHook → Guardrails
            ├── ApprovalHook
            └── CheckpointHook → CheckpointStore
    """
    stream_manager = StreamManager()
    event_publisher = RunEventPublisher(stream_manager)
    checkpoint_store = CheckpointStore()
    # Order matters: guardrails deny before approval is requested, and the
    # checkpoint hook runs last so it records the final state of each step.
    hook_runner = HookRunner(
        [
            TracingHook(),
            StreamingHook(event_publisher),
            GuardrailHook(Guardrails()),
            RBACPermissionHook(),
            ApprovalHook(),
            CheckpointHook(checkpoint_store),
        ]
    )

    agent_loop = AgentLoop(
        llm_client=LLMClient(),
        mcp_client=MCPClient(MCP_GATEWAY_URL),
    )
    agent_orchestrator = AgentOrchestrator(
        agent_loop=agent_loop,
        skill_loader=SkillLoader(),
    )
    agent_run_service = AgentRunService(
        context_builder=ContextBuilder(),
        agent_orchestrator=agent_orchestrator,
        hooks=hook_runner,
        checkpoint_store=checkpoint_store,
    )

    return ApplicationDependencies(
        agent_run_service=agent_run_service,
        agent_streaming_service=AgentStreamingService(stream_manager),
        event_store=EventStore(),
    )
