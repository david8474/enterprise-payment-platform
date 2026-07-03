// Package middleware provides Gin middleware for the Payment Service.
// All cross-cutting concerns live here; handlers stay pure.
package middleware

import (
	"context"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/golang-jwt/jwt/v5"
	"github.com/google/uuid"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/propagation"
	semconv "go.opentelemetry.io/otel/semconv/v1.26.0"
	oteltrace "go.opentelemetry.io/otel/trace"
	"go.uber.org/zap"

	"github.com/payment-platform/payment-service/internal/contract"
)

// ── Context key types (avoid string collisions) ──────────────────────

type contextKey string

const (
	ctxMerchantID contextKey = "merchant_id"
	ctxUserRole   contextKey = "user_role"
	ctxRequestID  contextKey = "request_id"
	ctxTraceID    contextKey = "trace_id"
)

// ── JWT Claims ────────────────────────────────────────────────────────

// ServiceClaims is the expected JWT payload for inter-service tokens.
// The Auth Service embeds these claims when it forwards requests.
type ServiceClaims struct {
	jwt.RegisteredClaims
	Email  string `json:"email,omitempty"`
	Role   string `json:"role"`
	Grant  string `json:"grant,omitempty"` // "client_credentials" for M2M tokens
	Scope  string `json:"scope,omitempty"`
}

// ── Middleware: RequestID ──────────────────────────────────────────────

// RequestID propagates or generates a unique X-Request-ID for every request.
// The ID is stored in the Gin context and echoed in the response header.
func RequestID() gin.HandlerFunc {
	return func(c *gin.Context) {
		reqID := c.GetHeader(contract.HeaderRequestID)
		if reqID == "" {
			reqID = uuid.New().String()
		}
		c.Set(string(ctxRequestID), reqID)
		c.Header(contract.HeaderRequestID, reqID)
		c.Next()
	}
}

// ── Middleware: StructuredLogger ──────────────────────────────────────

// StructuredLogger logs every request as a structured JSON line via zap.
// Captures: method, path, status, latency, request_id, trace_id, merchant_id.
func StructuredLogger(logger *zap.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		start := time.Now()
		path := c.Request.URL.Path

		c.Next()

		reqID, _ := c.Get(string(ctxRequestID))
		traceID, _ := c.Get(string(ctxTraceID))
		merchantID, _ := c.Get(string(ctxMerchantID))

		fields := []zap.Field{
			zap.String("method", c.Request.Method),
			zap.String("path", path),
			zap.Int("status", c.Writer.Status()),
			zap.Duration("latency", time.Since(start)),
			zap.String("request_id", toString(reqID)),
			zap.String("trace_id", toString(traceID)),
			zap.String("merchant_id", toString(merchantID)),
			zap.Int("bytes_out", c.Writer.Size()),
		}
		if len(c.Errors) > 0 {
			fields = append(fields, zap.String("errors", c.Errors.String()))
		}
		logger.Info("http_request", fields...)
	}
}

// ── Middleware: OTelTracing ───────────────────────────────────────────

// OTelTracing extracts W3C traceparent from incoming request headers
// and starts a child span for the current handler.  The span is ended
// after the handler returns.  The trace ID is stored in the Gin context
// so the logger can include it on every log line.
func OTelTracing(serviceName string) gin.HandlerFunc {
	tracer := otel.Tracer(serviceName)
	propagator := otel.GetTextMapPropagator()

	return func(c *gin.Context) {
		// Extract trace context from incoming headers (W3C traceparent)
		ctx := propagator.Extract(c.Request.Context(), propagation.HeaderCarrier(c.Request.Header))

		spanName := c.Request.Method + " " + c.FullPath()
		ctx, span := tracer.Start(ctx, spanName,
			oteltrace.WithSpanKind(oteltrace.SpanKindServer),
			oteltrace.WithAttributes(
				semconv.HTTPMethodKey.String(c.Request.Method),
				semconv.HTTPRouteKey.String(c.FullPath()),
				semconv.HTTPSchemeKey.String("http"),
				attribute.String("service.name", serviceName),
			),
		)
		defer span.End()

		// Store trace ID in context for logger
		c.Set(string(ctxTraceID), span.SpanContext().TraceID().String())
		c.Request = c.Request.WithContext(ctx)

		c.Next()

		// Record HTTP status on span after handler completes
		span.SetAttributes(semconv.HTTPStatusCodeKey.Int(c.Writer.Status()))
		if c.Writer.Status() >= 500 {
			span.RecordError(nil) // marks span as error
		}
	}
}

// ── Middleware: InterServiceAuth ──────────────────────────────────────

// InterServiceAuth validates the Bearer JWT on every inbound request.
// The Auth Service issues these tokens; the Payment Service validates them
// locally using the shared HMAC secret — no round-trip to Auth Service.
//
// On success, X-Merchant-ID and X-User-Role are extracted from JWT claims
// and written to the Gin context so handlers can read them without
// re-parsing the token.
func InterServiceAuth(jwtSecret string) gin.HandlerFunc {
	return func(c *gin.Context) {
		authHeader := c.GetHeader("Authorization")
		if authHeader == "" {
			abortProblem(c, http.StatusUnauthorized,
				"https://errors.payment-platform.io/unauthorized",
				"Unauthorized",
				"Authorization header is required",
			)
			return
		}

		parts := strings.SplitN(authHeader, " ", 2)
		if len(parts) != 2 || !strings.EqualFold(parts[0], "bearer") {
			abortProblem(c, http.StatusUnauthorized,
				"https://errors.payment-platform.io/invalid-token",
				"Invalid Token",
				"Authorization header must use Bearer scheme",
			)
			return
		}

		tokenStr := parts[1]
		claims, err := validateJWT(tokenStr, jwtSecret)
		if err != nil {
			abortProblem(c, http.StatusUnauthorized,
				"https://errors.payment-platform.io/invalid-token",
				"Invalid Token",
				err.Error(),
			)
			return
		}

		// Inject merchant ID — prefer header injected by Auth Service;
		// fall back to JWT subject (for direct M2M calls).
		merchantID := c.GetHeader(contract.HeaderMerchantID)
		if merchantID == "" {
			merchantID = claims.Subject
		}
		c.Set(string(ctxMerchantID), merchantID)
		c.Set(string(ctxUserRole), claims.Role)

		// Propagate verified claims downstream via request context
		ctx := context.WithValue(c.Request.Context(), ctxMerchantID, merchantID)
		ctx = context.WithValue(ctx, ctxUserRole, claims.Role)
		c.Request = c.Request.WithContext(ctx)

		c.Next()
	}
}

// ── Middleware: APIVersion ────────────────────────────────────────────

// APIVersion echoes the current API version in every response header
// so clients can detect version mismatches without parsing the URL.
func APIVersion() gin.HandlerFunc {
	return func(c *gin.Context) {
		c.Header(contract.HeaderAPIVersion, contract.CurrentVersion)
		c.Next()
	}
}

// ── Middleware: Recovery ──────────────────────────────────────────────

// Recovery catches panics and returns RFC 7807 Problem+JSON instead of
// the default Gin HTML 500 page.
func Recovery(logger *zap.Logger) gin.HandlerFunc {
	return func(c *gin.Context) {
		defer func() {
			if r := recover(); r != nil {
				reqID, _ := c.Get(string(ctxRequestID))
				logger.Error("panic recovered",
					zap.Any("panic", r),
					zap.String("request_id", toString(reqID)),
					zap.String("path", c.Request.URL.Path),
				)
				abortProblem(c, http.StatusInternalServerError,
					"https://errors.payment-platform.io/internal-error",
					"Internal Server Error",
					"An unexpected error occurred. Please contact support.",
				)
			}
		}()
		c.Next()
	}
}

// ── Helpers ───────────────────────────────────────────────────────────

func validateJWT(tokenStr, secret string) (*ServiceClaims, error) {
	token, err := jwt.ParseWithClaims(tokenStr, &ServiceClaims{}, func(t *jwt.Token) (any, error) {
		if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, jwt.ErrSignatureInvalid
		}
		return []byte(secret), nil
	})
	if err != nil {
		return nil, err
	}
	claims, ok := token.Claims.(*ServiceClaims)
	if !ok || !token.Valid {
		return nil, jwt.ErrTokenSignatureInvalid
	}
	return claims, nil
}

// abortProblem writes an RFC 7807 Problem+JSON response and aborts the chain.
func abortProblem(c *gin.Context, status int, problemType, title, detail string) {
	reqID, _ := c.Get(string(ctxRequestID))
	c.AbortWithStatusJSON(status, contract.ProblemDetail{
		Type:     problemType,
		Title:    title,
		Status:   status,
		Detail:   detail,
		Instance: c.Request.URL.Path,
		Extensions: map[string]any{
			"request_id": toString(reqID),
		},
	})
}

func toString(v any) string {
	if v == nil {
		return ""
	}
	s, _ := v.(string)
	return s
}

// GetMerchantID retrieves the merchant UUID from the Gin context (set by InterServiceAuth).
func GetMerchantID(c *gin.Context) (uuid.UUID, bool) {
	v, exists := c.Get(string(ctxMerchantID))
	if !exists {
		return uuid.UUID{}, false
	}
	id, err := uuid.Parse(toString(v))
	return id, err == nil
}

// GetUserRole retrieves the role string from the Gin context.
func GetUserRole(c *gin.Context) string {
	v, _ := c.Get(string(ctxUserRole))
	return toString(v)
}

// GetRequestID retrieves the request ID from the Gin context.
func GetRequestID(c *gin.Context) string {
	v, _ := c.Get(string(ctxRequestID))
	return toString(v)
}
