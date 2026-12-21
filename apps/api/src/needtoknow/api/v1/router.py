"""Version 1 API router."""

from fastapi import APIRouter

from needtoknow.api.v1 import documents, health

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(documents.router)
# TODO(phase-2): auth dependency on every route except /health.
