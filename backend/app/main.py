"""Application factory.

Startup order:
1. Settings are validated (fail fast).
2. Logging is configured.
3. Storage is opened and its byte-range capability is self-tested.
No dataset, layer or tile route exists in Mission 003.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import request_id_var, setup_logging
from app.modules.storage.base import StorageError
from app.modules.storage.factory import get_storage

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    setup_logging("DEBUG" if settings.debug else "INFO")
    log.info("startup", extra={"config": settings.describe()})

    storage = get_storage()
    if not storage.verify_range_support():
        # A defective adapter must fail at startup, not at request time.
        raise RuntimeError("storage byte-range self-test failed; check the storage backend")
    log.info("storage ready", extra={"backend": settings.storage_backend})
    yield
    log.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="TERRAMAP API",
        version=__version__,
        docs_url="/api/docs" if not settings.is_production_like else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if not settings.is_production_like else None,
        lifespan=lifespan,
    )

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "Authorization", "X-Request-Id"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("X-Request-Id")
        request_id = incoming if incoming and len(incoming) <= 64 else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-Id"] = request_id
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content=exc.to_problem(instance=str(request.url.path)),
            media_type="application/problem+json",
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"field": ".".join(str(part) for part in item.get("loc", [])),
             "message": item.get("msg", "invalid value")}
            for item in exc.errors()
        ]
        problem = AppError(
            code=ErrorCode.VALIDATION_FAILED, message="request validation failed", status=422,
            errors=errors,
        )
        return JSONResponse(
            status_code=422,
            content=problem.to_problem(instance=str(request.url.path)),
            media_type="application/problem+json",
        )

    @app.exception_handler(StorageError)
    async def handle_storage(request: Request, exc: StorageError) -> JSONResponse:
        problem = AppError(
            code=ErrorCode.STORAGE_ERROR, message="storage operation failed", status=500
        )
        log.error("storage error", extra={"type": type(exc).__name__})
        return JSONResponse(
            status_code=500,
            content=problem.to_problem(instance=str(request.url.path)),
            media_type="application/problem+json",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled error")
        problem = AppError(
            code=ErrorCode.INTERNAL_ERROR, message="internal error", status=500
        )
        return JSONResponse(
            status_code=500,
            content=problem.to_problem(instance=str(request.url.path)),
            media_type="application/problem+json",
        )

    app.include_router(api_router, prefix=settings.api_v1_prefix)
    return app


app = create_app()
