"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from needtoknow.api.v1.router import router as v1_router
from needtoknow.config import Settings, get_settings
from needtoknow.db.redis import make_redis
from needtoknow.db.session import make_engine, make_session_factory
from needtoknow.errors import register_error_handlers
from needtoknow.jobs import ArqEnqueuer
from needtoknow.middleware import RequestIDMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        await app.state.enqueuer.close()
        app.state.redis.close()
        app.state.engine.dispose()

    app = FastAPI(
        title="Need-to-Know RAG API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if settings.app_env != "prod" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "prod" else None,
    )
    # Neither factory connects until first use.
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url, settings.health_timeout_s)
    app.state.session_factory = make_session_factory(app.state.engine)
    app.state.redis = make_redis(settings.redis_url, settings.health_timeout_s)
    app.state.enqueuer = ArqEnqueuer(settings.redis_url)

    app.add_middleware(RequestIDMiddleware)
    register_error_handlers(app)
    app.include_router(v1_router)
    # TODO(phase-2): CORS, security headers, rate limiting.
    return app


app = create_app()
