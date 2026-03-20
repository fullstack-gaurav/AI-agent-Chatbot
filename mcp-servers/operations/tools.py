from common.db import clamp_limit, query


def register(mcp) -> None:
    @mcp.tool()
    def latest_run_status(run_id: int) -> dict:
        """Return the newest agentrun_events row for one run."""
        rows = query(
            """
            SELECT id, run_id, event_type, payload, created_at
            FROM agentrun_events
            WHERE run_id = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (run_id,),
        )
        return {"run_id": run_id, "status": rows[0] if rows else None}

    @mcp.tool()
    def recent_runs(limit: int = 20) -> dict:
        """Return the latest status of the most recently updated runs."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT run_id, event_type, created_at
            FROM (
                SELECT DISTINCT ON (run_id) run_id, event_type, created_at, id
                FROM agentrun_events
                ORDER BY run_id, id DESC
            ) latest
            ORDER BY id DESC
            LIMIT %s
            """,
            (size,),
        )
        return {"rows": rows}
