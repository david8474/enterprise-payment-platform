#!/bin/sh
# docker-entrypoint.sh
# Runs Alembic migrations then starts uvicorn.
# Using sh (not bash) for maximum portability in slim images.
set -e

echo "[entrypoint] Running database migrations..."
alembic upgrade head

echo "[entrypoint] Starting auth-service..."
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --workers "${UVICORN_WORKERS:-2}" \
    --loop uvloop \
    --http httptools \
    --proxy-headers \
    --forwarded-allow-ips "*" \
    --log-level "${LOG_LEVEL:-info}"
