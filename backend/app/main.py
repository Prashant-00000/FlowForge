from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.executions import router as executions_router
from app.api.health import router as health_router
from app.api.workflow_management import router as workflow_management_router
from app.api.workflows import router as workflows_router
from app.api.workspaces import router as workspaces_router
from app.core.config import settings
from app.engine.execution_runtime import execution_adapter


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    execution_adapter.start_watchdog()
    try:
        yield
    finally:
        execution_adapter.stop_watchdog()

app = FastAPI(
    title="FlowForge API",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
app.include_router(workspaces_router, prefix="/api/v1")
app.include_router(workflows_router, prefix="/api/v1")
app.include_router(workflow_management_router, prefix="/api/v1")
app.include_router(executions_router, prefix="/api/v1")
