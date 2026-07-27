from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import redis
import structlog
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parents[2]
RUN_ID: ContextVar[str] = ContextVar("run_id", default="-")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
LOG_TTL_SECONDS = 60 * 15


class RedisLogSink:
    """A structlog processor that writes the same event to stdout and Redis."""

    def __init__(self, client: redis.Redis) -> None:
        self.client = client

    def __call__(
        self, _logger: Any, _method: str, event: dict[str, Any]
    ) -> dict[str, Any]:
        event = dict(event)
        event.setdefault("run_id", RUN_ID.get())
        event.setdefault("timestamp", time.time())
        payload = json.dumps(event, default=str)

        # stdout is emitted by structlog's JSONRenderer after this processor.
        try:
            key = f"live-logging:run:{event['run_id']}"
            self.client.rpush(key, payload)
            self.client.expire(key, LOG_TTL_SECONDS)
        except redis.RedisError as exc:
            # Logging must not take down the business endpoint when Redis is down.
            print(
                json.dumps({"event": "redis_log_write_failed", "error": str(exc)}),
                flush=True,
            )
        return event


def configure_logging(client: redis.Redis) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            RedisLogSink(client),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(0),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
    configure_logging(client)
    app.state.redis = client
    yield
    client.close()


app = FastAPI(title="Live logging demo", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


class ComplicatedDemo:
    def __init__(self, logger: Any) -> None:
        self.logger = logger.bind(component="ComplicatedDemo")
        self.logger.info("object_initialized")

    async def process(self, steps: int) -> dict[str, Any]:
        self.logger.info("processing_started", steps=steps)
        values = []
        for step in range(1, steps + 1):
            await asyncio.sleep(0.75)
            value = step * step
            values.append(value)
            self.logger.info("step_completed", step=step, value=value)
        result = {"steps": steps, "values": values, "total": sum(values)}
        self.logger.info("processing_finished", result=result)
        return result


@app.middleware("http")
async def request_run_id(request: Request, call_next):
    run_id = uuid.uuid4().hex
    token = RUN_ID.set(run_id)
    structlog.contextvars.bind_contextvars(run_id=run_id)
    try:
        response = await call_next(request)
        response.headers["X-Run-ID"] = run_id
        return response
    finally:
        structlog.contextvars.clear_contextvars()
        RUN_ID.reset(token)


@app.get("/")
async def frontend() -> FileResponse:
    return FileResponse(ROOT / "static" / "index.html")


async def run_demo(logger: Any, steps: int) -> None:
    result = await ComplicatedDemo(logger).process(steps)
    logger.info("request_completed", result=result)


@app.post("/do-something")
async def do_something(
    request: Request, background_tasks: BackgroundTasks
) -> dict[str, Any]:
    logger = structlog.get_logger().bind(route="/do-something", run_id=RUN_ID.get())
    logger.info("request_received")
    body = (
        await request.json()
        if request.headers.get("content-type", "").startswith("application/json")
        else {}
    )
    steps = max(1, min(int(body.get("steps", 5)), 20))
    background_tasks.add_task(run_demo, logger, steps)
    logger.info("processing_queued", steps=steps)
    return {"run_id": RUN_ID.get(), "status": "queued"}


@app.get("/logs/{run_id}")
async def logs(run_id: str) -> dict[str, Any]:
    if len(run_id) != 32 or any(char not in "0123456789abcdef" for char in run_id):
        return {"run_id": run_id, "logs": []}
    entries = app.state.redis.lrange(f"live-logging:run:{run_id}", 0, -1)
    return {"run_id": run_id, "logs": [json.loads(entry) for entry in entries]}
