import os

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://ds:ds@localhost:5432/ds")
REDIS_URL = ""
PLATFORM_BASE_URL = os.environ.get("PLATFORM_BASE_URL", "http://localhost:8081")
PLATFORM_API_KEY = os.environ.get("PLATFORM_API_KEY")

# The platform gateway is the only MCP address this service knows.
MCP_GATEWAY_URL = os.environ.get("MCP_GATEWAY_URL", "http://host.docker.internal:8081/mcp")

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

model_mapper = {"GPT": OPENAI_API_KEY}
