"""Liveness/readiness: checks Postgres and Redis."""

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from redis import Redis
from sqlalchemy import Engine, text

from needtoknow.db.redis import get_redis
from needtoknow.db.session import get_engine
from needtoknow.errors import ProblemResponse, problem

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

CheckStatus = Literal["ok", "error"]


class HealthChecks(BaseModel):
    database: CheckStatus
    redis: CheckStatus


class HealthResponse(BaseModel):
    status: Literal["ok"]
    checks: HealthChecks


def _check_database(engine: Engine) -> CheckStatus:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.warning("Health check: database unreachable", exc_info=True)
        return "error"
    return "ok"


def _check_redis(client: Redis) -> CheckStatus:
    try:
        client.ping()
    except Exception:
        logger.warning("Health check: redis unreachable", exc_info=True)
        return "error"
    return "ok"


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={503: {"content": {"application/problem+json": {}}}},
)
def health(
    request: Request,
    engine: Annotated[Engine, Depends(get_engine)],
    redis_client: Annotated[Redis, Depends(get_redis)],
) -> HealthResponse | ProblemResponse:
    checks = HealthChecks(database=_check_database(engine), redis=_check_redis(redis_client))
    if checks.database == "ok" and checks.redis == "ok":
        return HealthResponse(status="ok", checks=checks)
    return problem(
        request,
        503,
        detail="One or more dependencies are unavailable.",
        checks=checks.model_dump(),
    )
