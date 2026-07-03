# Dockerfile: Payment Service (Go)
# Multi-stage build — only the final binary is in the runtime image.
# Result: ~15MB scratch image with zero OS overhead and no shell to exploit.

# ── Stage 1: Build ───────────────────────────────────────────────────
FROM golang:1.23-alpine AS builder

# Install git and ca-certificates for VCS-based modules
RUN apk add --no-cache git ca-certificates tzdata

WORKDIR /build

# Cache dependency downloads before copying source
COPY go.mod go.sum ./
RUN go mod download && go mod verify

# Copy source and build
COPY . .

# CGO_ENABLED=0 produces a fully static binary (no libc dependency)
# -ldflags strips debug info and sets version from build arg
ARG VERSION=dev
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
    go build \
    -ldflags="-w -s -X main.version=${VERSION}" \
    -o /build/payment-service ./cmd/server

# ── Stage 2: Runtime (scratch = absolutely minimal) ──────────────────
FROM scratch AS runtime

# Bring in CA certs and timezone data from builder
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=builder /usr/share/zoneinfo /usr/share/zoneinfo

# Copy only the compiled binary
COPY --from=builder /build/payment-service /payment-service

# Non-root UID (scratch has no user management; we set the numeric UID)
USER 1001

EXPOSE 8080

ENTRYPOINT ["/payment-service"]
