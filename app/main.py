"""FastAPI application entry point:  uvicorn app.main:app --reload"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from app.agents.service import AgentService
from app.api.routes import agent, audit, dev
from app.config import settings

logging.getLogger("mcp").setLevel(logging.ERROR)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(settings.checkpoint_db).parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(settings.checkpoint_db) as saver:
        svc = AgentService(checkpointer=saver)
        await svc.start()
        app.state.agent = svc
        yield


def create_app(lifespan_override=None) -> FastAPI:
    app = FastAPI(title="Enterprise IT Operations Agent", version="0.1.0", lifespan=lifespan_override or lifespan)
    app.include_router(agent.router)
    app.include_router(audit.router)
    if settings.auth_mode == "dev":
        app.include_router(dev.router)

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    return app


app = create_app()
