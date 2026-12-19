from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Engine
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .api import router
from .config import Settings
from .db import make_engine, make_session_factory, upgrade_database
from .errors import DataTwinError
from .jobs import JobManager, cleanup_expired, recover_interrupted_jobs
from .security import LoginLimiter, verify_csrf
from .storage import Storage


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in (
            "request_id",
            "method",
            "path",
            "status_code",
            "duration_ms",
            "job_id",
            "export_id",
            "code",
            "error_type",
        ):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _configure_logging() -> None:
    logger = logging.getLogger("datatwin")
    if logger.handlers:
        return
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def _error_response(
    request_id: str,
    code: str,
    message: str,
    status_code: int,
    details: dict[str, object] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "details": details or {},
                "request_id": request_id,
            }
        },
    )


def create_app(settings: Settings | None = None, *, engine: Engine | None = None) -> FastAPI:
    _configure_logging()
    resolved_settings = settings or Settings.from_env()
    storage = Storage(resolved_settings.data_dir)
    db_engine = engine or make_engine(resolved_settings)
    session_factory = make_session_factory(db_engine)
    job_manager = JobManager(resolved_settings, storage, session_factory)
    maintenance_stop = threading.Event()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        upgrade_database(db_engine)
        recover_interrupted_jobs(session_factory, storage)
        cleanup_expired(session_factory, storage)

        def maintain() -> None:
            while not maintenance_stop.wait(6 * 60 * 60):
                try:
                    cleanup_expired(session_factory, storage)
                except Exception:
                    logging.getLogger("datatwin.maintenance").exception("retention cleanup failed")

        maintenance = threading.Thread(target=maintain, name="datatwin-retention", daemon=True)
        maintenance.start()
        try:
            yield
        finally:
            maintenance_stop.set()
            maintenance.join(timeout=5)
            job_manager.shutdown()
            db_engine.dispose()

    app = FastAPI(
        title="DataTwin API",
        summary="Local-first CSV and Excel comparison and reconciliation API",
        version=__version__,
        description="Uploads and comparisons are stored in the configured DataTwin data directory. Local mode has no account or telemetry requirement.",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.storage = storage
    app.state.engine = db_engine
    app.state.session_factory = session_factory
    app.state.job_manager = job_manager
    app.state.login_limiter = LoginLimiter()
    app.state.local_csrf_token = secrets.token_urlsafe(32)

    @app.middleware("http")
    async def request_guards(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id_header = request.headers.get("x-request-id", "")
        request_id = (
            request_id_header
            if request_id_header.isascii()
            and 0 < len(request_id_header) <= 80
            and all(char.isalnum() or char in "-_" for char in request_id_header)
            else str(uuid.uuid4())
        )
        request.state.request_id = request_id
        settings = request.app.state.settings
        response: Response

        if settings.mode == "hosted" and request.url.scheme != "https":
            response = _error_response(
                request_id,
                "HTTPS_REQUIRED",
                "Hosted DataTwin requests must use HTTPS.",
                400,
            )
            response.headers["X-Request-ID"] = request_id
            return response

        host_header = request.headers.get("host", "")
        host = urlsplit(f"//{host_header}").hostname
        if host is None or host.lower() not in {item.lower() for item in settings.allowed_hosts}:
            response = _error_response(
                request_id, "INVALID_HOST", "The request host is not allowed.", 400
            )
            response.headers["X-Request-ID"] = request_id
            return response

        origin = request.headers.get("origin")
        if origin is not None and origin not in settings.allowed_origins:
            response = _error_response(
                request_id, "INVALID_ORIGIN", "The request origin is not allowed.", 403
            )
            response.headers["X-Request-ID"] = request_id
            return response

        is_mutation = request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        if is_mutation:
            is_login = request.url.path == "/api/v1/auth/login" and request.method == "POST"
            if is_login:
                if origin not in settings.allowed_origins:
                    response = _error_response(
                        request_id,
                        "INVALID_ORIGIN",
                        "Sign-in requests must come from an allowed browser origin.",
                        403,
                    )
                    response.headers["X-Request-ID"] = request_id
                    return response
            elif not verify_csrf(request, settings):
                response = _error_response(
                    request_id,
                    "CSRF_VALIDATION_FAILED",
                    "The request could not be verified. Refresh the page and try again.",
                    403,
                )
                response.headers["X-Request-ID"] = request_id
                return response

        if request.method == "POST" and request.url.path == "/api/v1/datasets":
            declared = request.headers.get("content-length")
            if declared:
                try:
                    if int(declared) > settings.max_upload_bytes + 16 * 1024 * 1024:
                        response = _error_response(
                            request_id,
                            "UPLOAD_LIMIT_EXCEEDED",
                            "The upload exceeds the configured request size limit.",
                            413,
                        )
                        response.headers["X-Request-ID"] = request_id
                        return response
                except ValueError:
                    response = _error_response(
                        request_id,
                        "INVALID_CONTENT_LENGTH",
                        "The upload request length is invalid.",
                        400,
                    )
                    response.headers["X-Request-ID"] = request_id
                    return response
            original_receive = request.receive
            received = 0

            async def limited_receive():  # type: ignore[no-untyped-def]
                nonlocal received
                message = await original_receive()
                if message.get("type") == "http.request":
                    received += len(message.get("body", b""))
                    if received > settings.max_upload_bytes + 16 * 1024 * 1024:
                        raise DataTwinError(
                            "UPLOAD_LIMIT_EXCEEDED",
                            "The upload exceeds the configured request size limit.",
                            status_code=413,
                        )
                return message

            request._receive = limited_receive  # type: ignore[attr-defined]

        started = time.perf_counter()
        try:
            downstream_response: Response = await call_next(request)
            response = downstream_response
        except DataTwinError as exc:
            response = _error_response(
                request_id, exc.code, exc.message, exc.status_code, exc.details
            )
        except Exception:
            logging.getLogger("datatwin.http").exception(
                "unhandled request error",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                },
            )
            response = _error_response(
                request_id, "INTERNAL_ERROR", "The request failed unexpectedly.", 500
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
        if request.url.path.startswith("/api/v1/exports/") and request.url.path.endswith(
            "/download"
        ):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            )
        else:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
            )
        if settings.mode == "hosted" and request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if getattr(request.state, "login_cookie", None):
            response.set_cookie(
                key="datatwin_session",
                value=request.state.login_cookie,
                max_age=settings.session_ttl_hours * 3600,
                httponly=True,
                secure=settings.secure_cookies,
                samesite="strict",
                path="/",
            )
        if getattr(request.state, "clear_session_cookie", False):
            response.delete_cookie(
                key="datatwin_session",
                httponly=True,
                secure=settings.secure_cookies,
                samesite="strict",
                path="/",
            )
        logging.getLogger("datatwin.http").info(
            "request completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            },
        )
        return response

    @app.exception_handler(DataTwinError)
    async def datatwin_error_handler(request: Request, exc: DataTwinError) -> JSONResponse:
        return _error_response(
            getattr(request.state, "request_id", "unknown"),
            exc.code,
            exc.message,
            exc.status_code,
            exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        issues = [
            {
                "field": ".".join(str(part) for part in error.get("loc", ()) if part != "body"),
                "message": error.get("msg", "Invalid value"),
                "code": error.get("type", "invalid"),
            }
            for error in exc.errors()
        ]
        return _error_response(
            getattr(request.state, "request_id", "unknown"),
            "REQUEST_VALIDATION_FAILED",
            "Some request fields are invalid. Review the highlighted values and try again.",
            422,
            {"issues": issues},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            code, message = "NOT_FOUND", "The requested resource was not found."
        elif exc.status_code == 405:
            code, message = (
                "METHOD_NOT_ALLOWED",
                "This request method is not supported for the resource.",
            )
        else:
            code, message = "HTTP_ERROR", "The request could not be completed."
        return _error_response(
            getattr(request.state, "request_id", "unknown"), code, message, exc.status_code
        )

    @app.exception_handler(500)
    async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logging.getLogger("datatwin.http").exception(
            "internal server error",
            extra={"request_id": getattr(request.state, "request_id", "unknown")},
        )
        return _error_response(
            getattr(request.state, "request_id", "unknown"),
            "INTERNAL_ERROR",
            "The request failed unexpectedly.",
            500,
        )

    app.include_router(router)
    frontend_dist = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if frontend_dist.is_dir():
        app.mount(
            "/", StaticFiles(directory=frontend_dist, html=True, check_dir=True), name="frontend"
        )
    else:

        @app.get("/", include_in_schema=False)
        def frontend_not_built() -> HTMLResponse:
            return HTMLResponse(
                "<!doctype html><html lang='en'><meta charset='utf-8'><title>DataTwin API</title><body><main><h1>DataTwin API is running</h1><p>Build the frontend with <code>npm run build</code> to open the workbench here.</p><p><a href='/docs'>Open API documentation</a></p></main></body></html>"
            )

    return app


app = create_app()
