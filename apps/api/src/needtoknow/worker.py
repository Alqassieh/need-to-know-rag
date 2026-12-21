"""ARQ worker: runs ingestion jobs.

Run with: arq needtoknow.worker.WorkerSettings
"""

import asyncio
import uuid
from typing import Any, ClassVar

from arq import func
from arq.connections import RedisSettings
from arq.typing import WorkerCoroutine

from needtoknow.config import get_settings
from needtoknow.db.session import make_engine, make_session_factory
from needtoknow.domains.ingestion.embedder import make_embedder
from needtoknow.domains.ingestion.pipeline import ingest_document
from needtoknow.jobs import INGEST_JOB


async def ingest(ctx: dict[str, Any], document_id: str) -> str:
    # The pipeline is synchronous (SQLAlchemy, pypdf, ONNX): keep it off the event loop.
    status = await asyncio.to_thread(
        ingest_document,
        ctx["session_factory"],
        document_id=uuid.UUID(document_id),
        upload_dir=ctx["settings"].upload_dir,
        embedder=ctx["embedder"],
    )
    return status.value


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    ctx["settings"] = settings
    ctx["engine"] = make_engine(settings.database_url)
    ctx["session_factory"] = make_session_factory(ctx["engine"])
    ctx["embedder"] = make_embedder(settings)


async def shutdown(ctx: dict[str, Any]) -> None:
    ctx["engine"].dispose()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        # One try: the pipeline records failures itself; retrying would skip (not uploaded).
        func(ingest, name=INGEST_JOB, max_tries=1, timeout=600),
    ]
    on_startup: ClassVar[WorkerCoroutine | Any] = startup
    on_shutdown: ClassVar[WorkerCoroutine | Any] = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 2
    # Read by `arq --check` (the compose healthcheck).
    health_check_interval = 30
