"""FastAPI entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.admin_routes import router as admin_router
from app.api.chat_routes import router as chat_router
from app.api.me_routes import router as me_router
from app.auth.routes import router as auth_router
from app.config.settings import get_settings, validate_runtime_security

logger = logging.getLogger("society_scope.http")


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    validate_runtime_security()
    yield


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Secure hybrid RAG assistant for a housing society.",
    lifespan=_lifespan,
)

# Explicit origins from config (includes localhost dev + 'null' for local file:// UI).
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context_and_logging(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    req_id = "".join(c for c in req_id if c.isalnum() or c in "-_")[:48] or uuid.uuid4().hex[:12]
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Request-ID"] = req_id
    logger.info(
        json.dumps(
            {
                "event": "http_request",
                "request_id": req_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            }
        )
    )
    return response


# ---------------------------------------------------------------------------
# Error handling
# ---------------------------------------------------------------------------


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": "Validation error", "errors": exc.errors()},
    )


@app.exception_handler(Exception)
async def generic_exception_handler(request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# ---------------------------------------------------------------------------
# Health / readiness
# ---------------------------------------------------------------------------


@app.get("/health", tags=["system"])
def health():
    s = get_settings()
    return {
        "status": "ok",
        "app": s.app_name,
        "version": s.app_version,
        "env": s.app_env,
    }


@app.get("/health/data", tags=["system"])
def health_data():
    """Check that the workbook and state store are reachable without exposing paths."""
    s = get_settings()
    try:
        _ = s.members_data_path
        s.app_state_path.mkdir(parents=True, exist_ok=True)
        return {"status": "ok", "data_source": "workbook", "state_store": "reachable"}
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "detail": "data store unavailable"},
        )


@app.get("/ready", tags=["system"])
def readiness():
    """Verify data store, ONNX model file, and vector store are ready to serve traffic."""
    s = get_settings()
    try:
        _ = s.members_data_path
        s.app_state_path.mkdir(parents=True, exist_ok=True)
        model_ok = (s.models_path / "bge-m3-int8" / "model_int8.onnx").exists()
        from app.retrieval.vector_store import count_chunks

        chunks = count_chunks()
        if not model_ok:
            return JSONResponse(
                status_code=503,
                content={"status": "degraded", "detail": "embedding model missing"},
            )
        return {"status": "ready", "chunks": chunks}
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "detail": "service dependencies not ready"},
        )


# Routers
app.include_router(auth_router)
app.include_router(me_router)
app.include_router(admin_router)
app.include_router(chat_router)
