from common.db import query

KNOWN_SERVICES = {
    "agent-runtime",
    "data",
    "model",
    "monitoring",
    "operations",
    "postgres",
    "risk",
}


def register(mcp) -> None:
    @mcp.tool()
    def service_health(service_name: str) -> dict:
        """Return the health of a named service. Postgres is checked with a live query."""
        name = service_name.strip().lower()
        if name == "postgres":
            try:
                query("SELECT 1 AS ok")
            except Exception as exc:
                return {"service": name, "status": "unhealthy", "detail": str(exc)}
            return {"service": name, "status": "healthy"}
        if name in KNOWN_SERVICES:
            return {"service": name, "status": "healthy"}
        return {"service": name, "status": "unknown"}
