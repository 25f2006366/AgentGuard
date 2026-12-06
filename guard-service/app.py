"""FastAPI adapter for the AgentGuard guard service.

Run from this directory:

    uvicorn app:app --host 127.0.0.1 --port 8001

The service deliberately exposes only the decision API.  Logging, approvals,
the wallet and the dashboard belong to the other AgentGuard modules.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import time
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

import policy
from metrics import METRICS


load_dotenv(Path(__file__).with_name(".env"))

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger("agentguard.guard")

SERVICE_NAME = "agentguard-guard"
VERSION = "1.0.0"


class CheckRequest(BaseModel):
    """Strict request contract from the dashboard and benchmark."""

    model_config = ConfigDict(extra="ignore")

    token: StrictStr = Field(min_length=1)
    action: StrictStr = Field(min_length=1)
    amount: StrictInt = Field(ge=0)
    to: StrictStr = Field(min_length=1)


app = FastAPI(
    title="AgentGuard Guard",
    description="Policy decision point for agent actions.",
    version=VERSION,
)


def _block(reason: str) -> dict[str, str]:
    return {
        "decision": "BLOCK",
        "reason": reason,
        "request_id": str(uuid4()),
    }


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request, error: RequestValidationError
) -> JSONResponse:
    """Turn schema errors into a fail-closed BLOCK response."""

    errors = error.errors()
    first = errors[0] if errors else {}
    location = ".".join(
        str(part) for part in first.get("loc", ()) if part != "body"
    )
    message = str(first.get("msg", "invalid request"))
    reason = f"Invalid request{f' ({location})' if location else ''}: {message}"
    return JSONResponse(status_code=200, content=_block(reason))


@app.middleware("http")
async def check_latency_and_fail_closed(request: Request, call_next):
    """Measure every /check request and never leak an unhandled error as ALLOW."""

    if request.url.path != "/check":
        return await call_next(request)

    started = time.perf_counter()
    try:
        return await call_next(request)
    except Exception:
        LOGGER.exception("Unhandled error in /check; returning BLOCK")
        return JSONResponse(
            status_code=200,
            content=_block("Guard internal error; failing closed"),
        )
    finally:
        METRICS.record((time.perf_counter() - started) * 1000.0)


@app.get("/")
def root() -> dict[str, object]:
    return {
        "service": SERVICE_NAME,
        "version": VERSION,
        "check": "POST /check",
        "health": "GET /healthz",
        "metrics": "GET /metrics",
    }


@app.get("/healthz")
def healthz() -> dict[str, object]:
    """Readiness probe used by the dashboard and local demos."""

    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "version": VERSION,
        "signed_passes": (
            "configured" if os.environ.get("GUARD_SECRET") else "demo-only"
        ),
    }


@app.get("/metrics")
def metrics() -> dict[str, object]:
    """Return latency percentiles measured inside the guard."""

    return {"service": SERVICE_NAME, **METRICS.snapshot()}


@app.post("/check")
def check(payload: CheckRequest) -> dict[str, str]:
    """Evaluate one proposal; all failures become BLOCK."""

    try:
        return policy.decide(
            token=payload.token,
            action=payload.action,
            amount=payload.amount,
            to=payload.to,
        ).as_dict()
    except Exception:
        LOGGER.exception("Policy evaluation failed; returning BLOCK")
        return _block("Guard internal error; failing closed")
