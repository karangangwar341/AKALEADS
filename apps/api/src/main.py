from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import get_settings
from core.exceptions import AppError
from core.logging import configure_logging
from core.responses import error_response
from database.seed import seed_database
from database.session import Base, SessionLocal, engine
from modules.approvals_router import router as approvals_router
from modules.audits_router import router as audits_router
from modules.auth_router import router as auth_router
from modules.campaigns_router import router as campaigns_router
from modules.comms_router import router as comms_router
from modules.crm_router import router as crm_router
from modules.leads_router import router as leads_router
from modules.platform_router import router as platform_router
from modules.public_intake_router import router as public_intake_router
from modules.web_analytics_router import router as web_analytics_router
from security.rate_limit import SlidingWindowRateLimiter

settings = get_settings()
configure_logging()
logger = logging.getLogger("aka.api")
rate_limiter = SlidingWindowRateLimiter(max_requests=240, window_seconds=60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_production_security()
    Base.metadata.create_all(bind=engine)
    if settings.auto_seed:
        with SessionLocal() as db:
            seed_database(db)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="AI-powered business development and sales automation platform for AKA Innovations",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Intake-Key", "X-Webhook-Signature"],
)


@app.middleware("http")
async def add_request_id(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or str(uuid4())
    request.state.request_id = req_id
    # Prefer platform-set CF-Connecting-IP; otherwise take rightmost untrusted X-Forwarded-For hop
    cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
    raw_xff = request.headers.get("X-Forwarded-For", "")
    if cf_ip:
        client_ip = cf_ip
    elif raw_xff:
        hops = [h.strip() for h in raw_xff.split(",") if h.strip()]
        client_ip = hops[-1] if hops else (request.client.host if request.client else "unknown")
    else:
        client_ip = request.client.host if request.client else "unknown"
    path = request.url.path
    if path.endswith("/auth/login"):
        limit, bucket = 8, "login"
    elif path.endswith("/public/inquiries"):
        limit, bucket = 15, "intake"
    elif "/public/audits/" in path:
        limit, bucket = 20, "public_audit"
    elif path.endswith("/public/track"):
        limit, bucket = 120, "track"
    else:
        limit, bucket = 240, "api"
    key = f"{bucket}:{client_ip}"
    if not rate_limiter.allow(key, max_requests=limit, window_seconds=60):
        return JSONResponse(
            status_code=429,
            content=error_response("RATE_LIMITED", "Too many requests; please retry shortly", request_id=req_id),
        )
    response = await call_next(request)
    response.headers["X-Request-ID"] = req_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if "/public/audits/" in path:
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Pragma"] = "no-cache"
    else:
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if path.startswith(f"{settings.api_prefix}/auth"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(exc.code, exc.message, exc.details, getattr(request.state, "request_id", None)),
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content=error_response(
            "VALIDATION_ERROR",
            "Request validation failed",
            [{"loc": list(e.get("loc", [])), "msg": e.get("msg", "")} for e in exc.errors()],
            getattr(request.state, "request_id", None),
        ),
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception):
    req_id = getattr(request.state, "request_id", None)
    logger.exception("unhandled_api_error request_id=%s path=%s", req_id, request.url.path)
    # Never leak stack traces or internal exception messages to API callers
    return JSONResponse(
        status_code=500,
        content=error_response(
            "INTERNAL_ERROR",
            "An unexpected internal error occurred",
            request_id=req_id,
        ),
    )


prefix = settings.api_prefix
for r in (
    auth_router,
    leads_router,
    audits_router,
    campaigns_router,
    approvals_router,
    comms_router,
    crm_router,
    platform_router,
    public_intake_router,
    web_analytics_router,
):
    app.include_router(r, prefix=prefix)


@app.get("/")
def root():
    return {"name": settings.app_name, "api": f"{prefix}/health/live"}
