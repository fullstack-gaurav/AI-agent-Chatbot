from contextlib import asynccontextmanager
from fastapi import FastAPI
from api.auth import router as auth_router
from api.mcp_gateway import (gateway, gateway_app)

@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with gateway.session_manager.run():
        yield


app = FastAPI(title="Platform service", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# A root mount is a catch-all route, so it must follow FastAPI's own routes.
app.mount("/", gateway_app)


