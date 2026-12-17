import asyncio
import logging
import os
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api import calling_agent
from api.routes import router
from api.storage import init_db
from config import settings
from logging_config import setup_logging

setup_logging()
logger = logging.getLogger("skillmatch.main")


async def _telegram_polling_loop() -> None:
    """Short-polls Telegram updates every 2.5s without holding locks or starving HTTP routes."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as poller_client:
        while True:
            try:
                if settings.telegram_configured():
                    await calling_agent.sync_telegram_updates(poller_client, timeout=0)
                    await asyncio.sleep(2.5)
                else:
                    await asyncio.sleep(5.0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Telegram polling iteration error: %s", exc)
                await asyncio.sleep(3.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    timeout = httpx.Timeout(settings.request_timeout_seconds, connect=10.0)
    app.state.http_client = httpx.AsyncClient(timeout=timeout)
    poller_task: asyncio.Task | None = None
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        poller_task = asyncio.create_task(_telegram_polling_loop())
    try:
        yield
    finally:
        if poller_task is not None:
            poller_task.cancel()
            try:
                await poller_task
            except asyncio.CancelledError:
                pass
        await app.state.http_client.aclose()


app = FastAPI(
    title="SkillMatch AI API",
    version="2.0.0",
    description="Hybrid semantic embedding, bipartite linear assignment, and AI reasoning engine",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.parsed_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key"],
)


@app.get("/")
async def root():
    return {
        "service": "SkillMatch AI API",
        "version": "2.0.0",
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
        "providers_status": "/api/v1/providers/status",
    }


@app.get("/health")
async def root_health():
    return {"status": "ok", "version": "2.0.0"}


app.include_router(router, prefix="/api/v1")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("main:app", host="0.0.0.0", port=port, reload=False)
