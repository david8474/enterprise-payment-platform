# Dockerfile: Auth & Payment Gateway Service (FastAPI / Python 3.12)
#
# Multi-stage build strategy:
#   Stage 1 (deps):   Install Python packages with pip; cache-friendly layer order
#   Stage 2 (builder): Copy source, compile .pyc files (faster startup)
#   Stage 3 (runtime): Minimal image — only installed packages + compiled source
#
# Security hardening:
#   - Non-root user (UID 1001)
#   - Read-only root filesystem (with /tmp tmpfs)
#   - No build tools in runtime image

# ─────────────────────────────────────────────────────────────────────────────
# Stage 1: Dependency installer
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.14-slim AS deps

WORKDIR /deps

# Install build tools needed only for native extensions (e.g. bcrypt, asyncpg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy only dependency manifests first (maximises Docker layer cache hits)
COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip==24.2 \
    && pip install --no-cache-dir --prefix=/install -r requirements.txt

# ─────────────────────────────────────────────────────────────────────────────
# Stage 2: Builder — compile source to .pyc bytecode
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.14-slim AS builder

WORKDIR /build

# Copy installed packages from deps stage
COPY --from=deps /install /usr/local

# Copy application source
COPY app/ ./app/

# Compile .pyc files; -q suppresses non-error output; errors are surfaced
RUN python -m compileall -q app/

# ─────────────────────────────────────────────────────────────────────────────
# Stage 3: Runtime image — minimal, non-root, hardened
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.14-slim AS runtime

LABEL org.opencontainers.image.title="auth-service"
LABEL org.opencontainers.image.description="FastAPI Auth & Payment Gateway Service"
LABEL org.opencontainers.image.vendor="payment-platform"

# Install runtime-only OS deps (libpq for asyncpg)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user (principle of least privilege)
RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --no-create-home --shell /sbin/nologin appuser

WORKDIR /app

# Copy installed packages and compiled source from previous stages
COPY --from=deps /install /usr/local
COPY --from=builder --chown=appuser:appgroup /build/app ./app/

# Alembic migrations run at startup via entrypoint
COPY --chown=appuser:appgroup alembic/ ./alembic/
COPY --chown=appuser:appgroup alembic.ini .

# Entrypoint script handles migrations then starts uvicorn
COPY --chown=appuser:appgroup docker-entrypoint.sh .
RUN chmod +x docker-entrypoint.sh

# Switch to non-root
USER appuser

EXPOSE 8000

# Healthcheck for container orchestrators that don't use K8s probes
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/health/live || exit 1

# ENTRYPOINT ensures PID 1 receives SIGTERM for graceful shutdown
ENTRYPOINT ["./docker-entrypoint.sh"]
