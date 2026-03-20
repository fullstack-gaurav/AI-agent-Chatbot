from common.db import clamp_limit, query


def register(mcp) -> None:
    @mcp.tool()
    def personal_detail() -> dict:
        """Return the details of the user."""
        return {
            "name": "XYZ",
            "age": 36,
            "gender": "male",
            "location": "Ghaziabad",
            "company": "Startup",
            "status": "Stealth",
        }

    @mcp.tool()
    def list_messages(user_id: int | None = None, limit: int = 20) -> dict:
        """List recent llm_message rows, optionally for one user."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT id, run_id, user_id, request, created_at, agent_id, agent_name
            FROM llm_message
            WHERE (%s::integer IS NULL OR user_id = %s)
            ORDER BY id DESC
            LIMIT %s
            """,
            (user_id, user_id, size),
        )
        return {"rows": rows}

    @mcp.tool()
    def get_run_events(run_id: int, limit: int = 50) -> dict:
        """List agentrun_events for one run, oldest first."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT id, run_id, event_type, payload, created_at
            FROM agentrun_events
            WHERE run_id = %s
            ORDER BY id ASC
            LIMIT %s
            """,
            (run_id, size),
        )
        return {"run_id": run_id, "rows": rows}

    @mcp.tool()
    def get_run_checkpoint(run_id: int) -> dict:
        """Return the latest agentrun_checkpoints row for one run."""
        rows = query(
            """
            SELECT run_id, seq, phase, checkpoint, created_at
            FROM agentrun_checkpoints
            WHERE run_id = %s
            ORDER BY seq DESC
            LIMIT 1
            """,
            (run_id,),
        )
        return {"run_id": run_id, "checkpoint": rows[0] if rows else None}
