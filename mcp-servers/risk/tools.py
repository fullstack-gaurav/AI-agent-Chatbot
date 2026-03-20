from common.db import clamp_limit, query


def register(mcp) -> None:
    @mcp.tool()
    def failed_runs(limit: int = 20) -> dict:
        """List recent failed events from agentrun_events."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT id, run_id, event_type, payload, created_at
            FROM agentrun_events
            WHERE event_type = 'failed'
            ORDER BY id DESC
            LIMIT %s
            """,
            (size,),
        )
        return {"rows": rows}

    @mcp.tool()
    def paused_runs(limit: int = 20) -> dict:
        """List runs whose latest checkpoint is waiting for human approval."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT run_id, seq, phase, created_at
            FROM agentrun_checkpoints
            WHERE phase = 'awaiting_approval'
            ORDER BY created_at DESC, run_id DESC
            LIMIT %s
            """,
            (size,),
        )
        return {"rows": rows}
