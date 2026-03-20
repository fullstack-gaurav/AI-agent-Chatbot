from fastapi import FastAPI, APIRouter

infra_router = APIRouter(tags=["Agent Infra"])


@infra_router.get("/health")
async def health():
    return {"Status": 200}


@infra_router.get("/readiness")
async def readiness():
    return {"Status": 200}

