import logging
import os
from contextlib import asynccontextmanager

from service.dependencies import build_application_dependencies
from routes.agent_route import agent_router
from routes.infra_route import infra_router
from observability.tracing import setup_tracing, shutdown_tracing
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

log_level = os.environ.get("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=log_level,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logging.getLogger().setLevel(log_level)


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_tracing()
    app.state.dependencies = build_application_dependencies()
    try:
        yield
    finally:
        shutdown_tracing()


app = FastAPI(
    title="Agent runtime service",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(agent_router)
app.include_router(infra_router)

if os.environ.get("OTEL_SDK_DISABLED", "").lower() != "true":
    FastAPIInstrumentor.instrument_app(app)
