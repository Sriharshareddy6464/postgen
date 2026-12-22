"""FastAPI application entrypoint.

Architectural invariant: FastAPI never runs GPU inference or communicates
directly with ComfyUI. All rendering runs asynchronously inside `worker`.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.auth import router as auth_router
from backend.app.api.campaigns import router as campaigns_router
from backend.app.api.clients import router as clients_router
from backend.app.api.health import router as health_router
from backend.app.api.internal import router as internal_router
from backend.app.api.registry import router as registry_router
from backend.app.config import get_settings

API_V1_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.5.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(health_router, prefix=API_V1_PREFIX)
    app.include_router(auth_router, prefix=API_V1_PREFIX)
    app.include_router(clients_router, prefix=API_V1_PREFIX)
    app.include_router(registry_router, prefix=API_V1_PREFIX)
    app.include_router(campaigns_router, prefix=API_V1_PREFIX)
    app.include_router(internal_router, prefix=API_V1_PREFIX)
    return app


app = create_app()
