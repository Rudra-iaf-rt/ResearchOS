"""Versioned API router.

WP-1 exposes operations endpoints. WP-3 adds identity. WP-4 registers the
workspace-scoped core resource collections. All paths sit beneath the
configured ``/api/v1`` prefix.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.collaboration import router as collaboration_router
from app.api.data_jobs import router as data_jobs_router
from app.api.integrations import router as integrations_router
from app.api.resources import register_resource_routers
from app.api.sync import router as sync_router
from app.api.v1 import health, identity, operations

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(identity.router)
api_router.include_router(operations.router)
register_resource_routers(api_router)
api_router.include_router(collaboration_router)
api_router.include_router(data_jobs_router)
api_router.include_router(integrations_router)
api_router.include_router(sync_router)

__all__ = ["api_router"]
