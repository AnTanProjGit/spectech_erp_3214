from contextlib import asynccontextmanager
import logging
import time

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.database import engine, get_db
from app.core.logging_config import (
    REQUEST_ID_HEADER,
    configure_logging,
    request_id_ctx,
    resolve_request_id,
)
from app.core.rate_limit import get_client_ip

settings = get_settings()
configure_logging(
    log_level=settings.log_level,
    log_format=settings.log_format,
    is_production=settings.is_production,
)
logger = logging.getLogger(__name__)
access_logger = logging.getLogger("specialtech.access")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.validate_security_settings()
    if settings.is_production and settings.bootstrap_setup_token.strip():
        logger.warning(
            "BOOTSTRAP_SETUP_TOKEN is active in production mode. Clear it in backend/.env after initial password setup."
        )
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    logger.info("SpecialTech AI ERP API started (env=%s, version=%s)", settings.app_env, settings.app_version)
    yield
    await engine.dispose()
    logger.info("SpecialTech AI ERP API stopped")


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="SpecialTech AI ERP — FastAPI + PostgreSQL 17 backend (2-contour branch isolation & 5-link driver accountability)",
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With", REQUEST_ID_HEADER],
    expose_headers=[REQUEST_ID_HEADER],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
    logger.exception(
        "Unhandled exception",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": 500,
        },
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": "Internal Server Error",
            "detail": "Внутренняя ошибка сервера",
            "requestId": request_id,
        },
    )


@app.middleware("http")
async def request_context_and_security_headers(request: Request, call_next):
    req_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
    token = request_id_ctx.set(req_id)
    started = time.perf_counter()
    client_ip = get_client_ip(request, trust_proxy=settings.trust_proxy_headers)
    if settings.is_production and request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin:
            allowed_origins = {value.rstrip("/") for value in settings.cors_origins}
            if origin.rstrip("/") not in allowed_origins:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    headers={REQUEST_ID_HEADER: req_id},
                    content={
                        "error": "Forbidden",
                        "detail": "Недопустимый Origin",
                        "requestId": req_id,
                    },
                )
    try:
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = req_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if request.url.path.startswith("/api/"):
            access_logger.info(
                "%s %s -> %s (%.2f ms)",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                    "client_ip": client_ip,
                },
            )
        return response
    except Exception:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 2)
        access_logger.exception(
            "Unhandled exception during request",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": 500,
                "duration_ms": duration_ms,
                "client_ip": client_ip,
            },
        )
        raise
    finally:
        request_id_ctx.reset(token)


# All uploaded files are served strictly via authenticated GET /api/v1/files/{file_id}
app.include_router(api_v1_router)


async def _check_db_ready(db: AsyncSession) -> bool:
    try:
        res = await db.execute(text("SELECT 1"))
        return res.scalar_one() == 1
    except Exception:
        return False


@app.get("/api/v1/health/live", tags=["Health"])
async def health_live() -> dict:
    """Liveness probe — confirms the FastAPI process responds without hitting PostgreSQL."""
    return {
        "status": "alive",
        "service": settings.app_name,
        "version": settings.app_version,
    }


@app.get("/api/v1/health/ready", tags=["Health"])
async def health_ready(db: AsyncSession = Depends(get_db)):
    """Readiness probe — returns HTTP 200 when PostgreSQL responds to SELECT 1, else HTTP 503."""
    db_ok = await _check_db_ready(db)
    payload = {
        "status": "ready" if db_ok else "not_ready",
        "service": settings.app_name,
        "version": settings.app_version,
        "database": "connected" if db_ok else "unavailable",
    }
    if not db_ok:
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content=payload)
    return payload


@app.get("/api/v1/health", tags=["Health"])
async def health_check(db: AsyncSession = Depends(get_db)) -> dict:
    db_ok = await _check_db_ready(db)
    return {
        "status": "ok" if db_ok else "degraded",
        "service": settings.app_name,
        "version": settings.app_version,
        "database": "connected" if db_ok else "unreachable",
    }


dist_root = settings.dist_path
dist_index = dist_root / "index.html"
dist_assets = dist_root / "assets"
if dist_assets.is_dir():
    app.mount("/assets", StaticFiles(directory=str(dist_assets)), name="spa-assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa_offline(full_path: str):
    if full_path.startswith(("api/", "uploads/")) or full_path in ("api", "uploads"):
        raise HTTPException(status_code=404, detail="Not Found")
    if not dist_index.is_file():
        return {
            "service": settings.app_name,
            "mode": "api_only",
            "hint": "Выполните 'npm run build' в корне проекта, чтобы FastAPI отдавал интерфейс локально без Node.js.",
        }
    if full_path:
        candidate = (dist_root / full_path).resolve()
        try:
            candidate.relative_to(dist_root)
            if candidate.is_file():
                return FileResponse(str(candidate))
        except ValueError:
            raise HTTPException(status_code=404, detail="Not Found")
    return FileResponse(str(dist_index))
