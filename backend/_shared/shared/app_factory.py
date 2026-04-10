"""
FastAPI app factory and Lambda handler factory.

Every Lambda calls create_app() + create_handler() — that's it.
All common config (CORS, exception handlers, lifespan, logging) lives here.
"""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mangum import Mangum

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)


def create_app(
    *,
    title: str,
    root_path: str,
    version: str = "1.0.0",
    on_startup: Callable | None = None,
) -> FastAPI:
    """
    Create a fully configured FastAPI app.

    Args:
        title:      Service name shown in OpenAPI docs
        root_path:  CloudFront prefix e.g. "/api/teams"
                    Fixes OpenAPI docs URLs when served behind CloudFront
        version:    API version string
        on_startup: Optional callable run once on cold start (e.g. ensure_tables)
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator:
        if on_startup:
            try:
                on_startup()
                logger.info("[%s] startup hook completed", title)
            except Exception as e:
                # Don't crash Lambda on DB bootstrap failure — log and continue
                logger.warning("[%s] startup hook failed: %s", title, e)
        yield

    app = FastAPI(
        title=title,
        version=version,
        root_path=root_path,
        lifespan=lifespan,
    )

    # ── CORS ──────────────────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Global exception handlers ─────────────────────────────────────────────

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error("Unhandled exception: %s", exc, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error", "detail": str(exc)},
        )

    return app


def create_handler(app: FastAPI) -> Callable:
    """
    Wrap a FastAPI app with Mangum and return a Lambda-compatible handler.

    The returned function IS the Lambda handler — assign it to `handler`
    at module level so Terraform's `function.handler` entrypoint works.

    Usage:
        handler = create_handler(app)
    """
    asgi = Mangum(app, lifespan="on")

    def handler(event: dict, context) -> dict:
        logger.debug("Lambda event: %s", json.dumps(event, default=str))
        return asgi(event, context)

    return handler