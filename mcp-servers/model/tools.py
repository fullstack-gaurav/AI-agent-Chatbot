from common.db import clamp_limit, query


def register(mcp) -> None:
    @mcp.tool()
    def list_recent_model_calls(limit: int = 20) -> dict:
        """List recent rows from llm_message."""
        size = clamp_limit(limit)
        rows = query(
            """
            SELECT id, run_id, user_id, request, agent_id, agent_name, created_at
            FROM llm_message
            ORDER BY id DESC
            LIMIT %s
            """,
            (size,),
        )
        return {"rows": rows}

    @mcp.tool()
    def count_calls_by_agent() -> dict:
        """Count llm_message rows grouped by agent name."""
        rows = query(
            """
            SELECT agent_name, COUNT(*) AS calls
            FROM llm_message
            GROUP BY agent_name
            ORDER BY calls DESC, agent_name ASC
            """
        )
        return {"rows": rows}
