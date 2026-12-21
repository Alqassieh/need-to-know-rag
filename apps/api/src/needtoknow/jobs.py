"""Enqueueing background jobs from the API."""

import uuid
from typing import Protocol

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings
from fastapi import Request

INGEST_JOB = "ingest_document"


class Enqueuer(Protocol):
    async def enqueue_ingest(self, document_id: uuid.UUID) -> None: ...


class ArqEnqueuer:
    """Connects to Redis on first use, so the API starts even if Redis is down."""

    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def enqueue_ingest(self, document_id: uuid.UUID) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        # A fixed job id: enqueueing the same document twice runs it once.
        await self._pool.enqueue_job(INGEST_JOB, str(document_id), _job_id=f"ingest:{document_id}")

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None


def get_enqueuer(request: Request) -> Enqueuer:
    enqueuer: Enqueuer = request.app.state.enqueuer
    return enqueuer
