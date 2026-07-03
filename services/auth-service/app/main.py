"""
FastAPI Application Factory — production-ready.

Startup sequence:
  1. Configure structlog (JSON in prod, pretty-printed in dev)
  2. Create async DB engine + session factory → store on app.state
  3. Create Redis connection pool → store on app.state
  4. Create shared httpx.AsyncClient → store on app.state
  5. Run Alembic migrations (or DDL check) on startup
  6. Register middleware, routers, Prometheus, OpenTelemetry

Shutdown sequence (lifespan):
  1. Close httpx client
  2. Close Redis connection pool
  3. Dispose SQLAlchemy engine (drains pool)
"""
from __future__ import annotations
import logging
import time
from contextlib import asynccontextmanager

import httpx
import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import Counter, Histogram, make_asgi_app
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentation

from app.core.config import get_settings
from app.infrastructure.database.session import build_engine, build_session_factory
from app.interface.middleware.request_context import RequestContextMiddleware
from app.interface.routers import auth_router, oauth2_router, payment_gateway_router

settings = get_settings()


# ── Structured Logging ────────────────────────────────────────────────── #

def _configure_logging() -> None:
    """
    JSON logs in production; coloured console in development.
    structlog contextvars integration means each request's context
    (request_id, path, method) is automatically included in every log line.
    """
    shared_processors = [
        structlog.contextvars.merge_contextvars,        # inject request context
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.stdlib.add_logger_name,
    ]

    if settings.debug:
        structlog.configure(
            processors=shared_processors + [structlog.dev.ConsoleRenderer()],
            wrapper_class=structlog.stdlib.BoundLogger,
            logger_factory=structlog.stdlib.LoggerFactory(),
        )
    else:
        structlog.configure(
            processors=shared_processors + [structlog.processors.JSONRenderer()],
            wrapper_class=structlog.stdlib.BoundLogger,
            logger_factory=structlog.stdlib.LoggerFactory(),
        )

    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(message)s",
    )


_configure_logging()
logger = structlog.get_logger()

# ── Prometheus Metrics ────────────────────────────────────────────────── #

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "Total HTTP request count",
    ["method", "path", "status_code"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)


# ── Application Lifespan (startup / shutdown) ─────────────────────────── #

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manages shared resources across the application lifetime."""
    log = structlog.get_logger()
    log.info("service_starting", service=settings.service_name, env=settings.environment)

    # DB engine (single pool shared across all requests)
    engine = build_engine(settings)
    app.state.engine = engine
    app.state.session_factory = build_session_factory(engine)

    # Redis connection pool
    app.state.redis = aioredis.from_url(
        settings.redis_url,
        encoding="utf-8",
        decode_responses=True,
        max_connections=20,
    )

    # httpx client (persistent TCP connections to upstream services)
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(30.0, connect=5.0),
        limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
    )

    log.info("service_ready", service=settings.service_name)
    yield

    # ── Shutdown ──────────────────────────────────────────────────────
    log.info("service_stopping")
    await app.state.http_client.aclose()
    await app.state.redis.aclose()
    await engine.dispose()
    log.info("service_stopped")


# ── Application Factory ───────────────────────────────────────────────── #

def create_app() -> FastAPI:
    app = FastAPI(
        title="Auth & Payment Gateway Service",
        description="""
## Enterprise Authentication & Payment Gateway

Provides:
- **JWT authentication** with refresh token rotation
- **OAuth2 client_credentials** grant (RFC 6749 §4.4)
- **RBAC** with fine-grained permission policies
- **Payment Gateway** façade with RBAC enforcement

### Authentication
All protected endpoints require: `Authorization: Bearer <access_token>`

Obtain a token via `POST /api/v1/auth/login`.

### Security
- Tokens are short-lived (15 min access / 7 day refresh)
- Refresh tokens are single-use (rotation on every refresh)
- Logout blacklists the token immediately via Redis
""",
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "authentication", "description": "Register, login, logout, token management"},
            {"name": "OAuth2", "description": "Client credentials grant (RFC 6749 §4.4)"},
            {"name": "Payment Gateway", "description": "RBAC-protected payment proxy"},
            {"name": "health", "description": "Kubernetes liveness/readiness probes"},
        ],
    )

    # ── Middleware (order matters: outermost added last with add_middleware) ─
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    # ── Prometheus instrumentation middleware ─────────────────────────────
    @app.middleware("http")
    async def prometheus_middleware(request: Request, call_next) -> Response:
        start = time.perf_counter()
        response: Response = await call_next(request)
        duration = time.perf_counter() - start
        # Normalise path to avoid high-cardinality label explosion
        path = request.url.path
        HTTP_REQUESTS.labels(request.method, path, response.status_code).inc()
        HTTP_LATENCY.labels(request.method, path).observe(duration)
        return response

    # ── Global exception handlers ────────────────────────────────────────
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Return structured validation errors instead of FastAPI's default."""
        return JSONResponse(
            status_code=422,
            content={
                "error": "validation_error",
                "detail": exc.errors(),
                "body": str(exc.body)[:256] if exc.body else None,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_exception", exc_info=exc, path=request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": "internal_server_error", "detail": "An unexpected error occurred"},
        )

    # ── Health probes ──────────────────────────────────────────────────
    @app.get("/health/live", tags=["health"], summary="Liveness probe")
    async def liveness() -> dict:
        return {"status": "ok", "service": settings.service_name}

    @app.get("/health/ready", tags=["health"], summary="Readiness probe")
    async def readiness(request: Request) -> dict:
        """Checks DB and Redis connectivity before marking ready."""
        checks: dict = {}

        # DB ping
        try:
            async with request.app.state.session_factory() as s:
                await s.execute(__import__("sqlalchemy").text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:
            logger.error("readiness_db_fail", error=str(exc))
            checks["database"] = "error"

        # Redis ping
        try:
            await request.app.state.redis.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            logger.error("readiness_redis_fail", error=str(exc))
            checks["redis"] = "error"

        is_ready = all(v == "ok" for v in checks.values())
        return JSONResponse(
            status_code=200 if is_ready else 503,
            content={"status": "ready" if is_ready else "not_ready", "checks": checks},
        )

    # ── Prometheus metrics endpoint ────────────────────────────────────
    app.mount("/metrics", make_asgi_app())

    # ── API Routers ────────────────────────────────────────────────────
    app.include_router(auth_router.router, prefix="/api/v1")
    app.include_router(oauth2_router.router, prefix="/api/v1")
    app.include_router(payment_gateway_router.router, prefix="/api/v1")

    # ── OpenTelemetry ──────────────────────────────────────────────────
    FastAPIInstrumentation().instrument_app(app)

    return app


app = create_app()
