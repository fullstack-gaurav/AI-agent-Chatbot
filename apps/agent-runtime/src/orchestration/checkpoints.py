from __future__ import annotations

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from config.constant import CheckpointPhase
from config.db_connection import db_connect
from runtime.hooks import AgentHooks, LoopState, RunContext
from schema.schemas import Request, SkillResponse
from security.principal import Principal

CHECKPOINT_SCHEMA_VERSION = 1


class CheckpointError(ValueError):
    """The run cannot be resumed from its latest checkpoint."""


class CheckpointConflictError(CheckpointError):
    """Another worker already advanced this run past the expected checkpoint."""


class Checkpoint(BaseModel):
    schema_version: int = CHECKPOINT_SCHEMA_VERSION
    run_id: int
    seq: int
    phase: CheckpointPhase
    request: Request
    model_type: str
    model_name: str
    principal: Principal | None = None
    skill: SkillResponse | None
    allowed_tools: list[str]
    state: LoopState
    elapsed_seconds: float
    created_at: datetime | None = None

    @property
    def resumable(self) -> bool:
        return self.phase != CheckpointPhase.COMPLETED and self.skill is not None


class CheckpointStore:
    def save(self, checkpoint: Checkpoint) -> None:
        try:
            with db_connect() as conn:
                conn.execute(
                    """
                    INSERT INTO agentrun_checkpoints (run_id, seq, phase, checkpoint)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        checkpoint.run_id,
                        checkpoint.seq,
                        checkpoint.phase.value,
                        Jsonb(checkpoint.model_dump(mode="json", exclude={"created_at"})),
                    ),
                )
        except psycopg.errors.UniqueViolation as exc:
            raise CheckpointConflictError(
                f"Run {checkpoint.run_id} already has checkpoint {checkpoint.seq}; "
                "another worker is running it"
            ) from exc

    def latest(self, run_id: int) -> Checkpoint | None:
        with db_connect() as conn:
            row = conn.execute(
                """
                SELECT checkpoint, created_at
                FROM agentrun_checkpoints
                WHERE run_id = %s
                ORDER BY seq DESC
                LIMIT 1
                """,
                (run_id,),
            ).fetchone()
        return self._to_checkpoint(row) if row else None

    def latest_seq(self, run_id: int) -> int:
        with db_connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS seq FROM agentrun_checkpoints WHERE run_id = %s",
                (run_id,),
            ).fetchone()
        return row["seq"]

    def history(self, run_id: int) -> list[Checkpoint]:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT checkpoint, created_at
                FROM agentrun_checkpoints
                WHERE run_id = %s
                ORDER BY seq ASC
                """,
                (run_id,),
            ).fetchall()
        return [self._to_checkpoint(row) for row in rows]

    @staticmethod
    def _to_checkpoint(row: dict) -> Checkpoint:
        return Checkpoint.model_validate(
            {**row["checkpoint"], "created_at": row["created_at"]}
        )


class CheckpointHook(AgentHooks):
    def __init__(self, store: CheckpointStore) -> None:
        self.store = store

    def on_checkpoint(self, ctx: RunContext, phase: CheckpointPhase) -> None:
        self._save(ctx, phase)

    def on_run_end(self, ctx: RunContext, output: str) -> None:
        self._save(ctx, CheckpointPhase.COMPLETED)

    def on_run_error(self, ctx: RunContext, error: Exception) -> None:
        if isinstance(error, CheckpointConflictError):
            return
        self._save(ctx, CheckpointPhase.FAILED)

    def _save(self, ctx: RunContext, phase: CheckpointPhase) -> None:
        seq = ctx.checkpoint_seq + 1
        self.store.save(
            Checkpoint(
                run_id=ctx.run_id,
                seq=seq,
                phase=phase,
                request=ctx.request,
                model_type=ctx.model_type,
                model_name=ctx.model_name,
                principal=ctx.principal,
                skill=ctx.skill,
                allowed_tools=sorted(ctx.allowed_tools),
                state=ctx.state,
                elapsed_seconds=ctx.elapsed_seconds,
            )
        )
        ctx.checkpoint_seq = seq
