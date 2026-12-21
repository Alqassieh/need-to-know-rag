"""Version 1 API router."""

from fastapi import APIRouter

from needtoknow.api.v1 import health

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
# TODO(phase-1b): documents upload/ingestion routes.
# TODO(phase-2): auth dependency on every route except /health.
