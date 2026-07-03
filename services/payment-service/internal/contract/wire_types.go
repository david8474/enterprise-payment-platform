// Package contract defines the canonical wire types shared between services.
// Both the Go Payment Service handler and the Python gateway client must agree
// on every field name, type, and validation rule.  This file is the single
// source of truth — if you change a field here, update the Python Pydantic
// mirror in app/infrastructure/gateway/contract.py immediately.
//
// Wire contract principles:
//   - All monetary amounts are STRINGS (decimal notation, never float)
//   - All IDs are UUID strings
//   - All timestamps are RFC 3339 (ISO 8601) UTC
//   - Errors use RFC 7807 Problem+JSON (type, title, status, detail, instance)
//   - API versioned via URL prefix (/api/v1/) and X-API-Version header
//   - Trace propagated via W3C traceparent header
package contract

// ── Request DTOs ─────────────────────────────────────────────────────

// CreatePaymentRequest is the inbound payload for POST /api/v1/payments.
// The MerchantID arrives via the X-Merchant-ID header injected upstream.
type CreatePaymentRequest struct {
	// CustomerID is the end-user making the payment (UUID string).
	CustomerID string `json:"customer_id" validate:"required,uuid4"`

	// Amount must be a decimal string (e.g. "99.99") — never a float.
	Amount string `json:"amount" validate:"required,decimal_positive"`

	// Currency is ISO 4217 (e.g. "USD").
	Currency string `json:"currency" validate:"required,len=3,alpha"`

	// Method identifies the payment rail.
	Method string `json:"method" validate:"required,oneof=card bank_transfer wallet"`

	// IdempotencyKey prevents duplicate charges on client retry.
	// Must be unique per merchant+amount+currency combination.
	IdempotencyKey string `json:"idempotency_key" validate:"required,min=8,max=128"`

	// Description is an optional human-readable label (max 512 chars).
	Description string `json:"description,omitempty" validate:"max=512"`
}

// ── Response DTOs ─────────────────────────────────────────────────────

// PaymentResponse is the canonical payment representation in all responses.
type PaymentResponse struct {
	ID             string `json:"id"`
	MerchantID     string `json:"merchant_id"`
	CustomerID     string `json:"customer_id"`
	Amount         string `json:"amount"`
	Currency       string `json:"currency"`
	Method         string `json:"method"`
	Status         string `json:"status"`
	IdempotencyKey string `json:"idempotency_key"`
	Description    string `json:"description"`
	CreatedAt      string `json:"created_at"`
	UpdatedAt      string `json:"updated_at"`
	CompletedAt    string `json:"completed_at,omitempty"`
	FailureReason  string `json:"failure_reason,omitempty"`
}

// ListPaymentsResponse wraps a paginated list of payments.
type ListPaymentsResponse struct {
	Data       []PaymentResponse `json:"data"`
	Total      int64             `json:"total"`
	Page       int               `json:"page"`
	PageSize   int               `json:"page_size"`
	HasMore    bool              `json:"has_more"`
}

// ── RFC 7807 Problem+JSON ─────────────────────────────────────────────

// ProblemDetail is the canonical error response (RFC 7807).
// Content-Type: application/problem+json
// All error responses from both services must use this structure.
type ProblemDetail struct {
	// Type is a URI reference identifying the problem type.
	Type string `json:"type"`

	// Title is a short, human-readable summary (does not change between occurrences).
	Title string `json:"title"`

	// Status mirrors the HTTP status code.
	Status int `json:"status"`

	// Detail is a human-readable explanation specific to this occurrence.
	Detail string `json:"detail"`

	// Instance is a URI reference identifying this specific occurrence.
	Instance string `json:"instance,omitempty"`

	// Extensions carry additional machine-readable data.
	Extensions map[string]any `json:"extensions,omitempty"`
}

// ── Standard Headers ──────────────────────────────────────────────────

// Header constants used on every inter-service request.
// Both services must read and propagate these on every hop.
const (
	// HeaderMerchantID carries the authenticated merchant UUID extracted
	// from the JWT by the Auth Service before forwarding.
	HeaderMerchantID = "X-Merchant-ID"

	// HeaderUserRole carries the role claim from the JWT.
	HeaderUserRole = "X-User-Role"

	// HeaderRequestID is a UUID generated per request for end-to-end correlation.
	// Propagated unchanged across all service hops.
	HeaderRequestID = "X-Request-ID"

	// HeaderAPIVersion carries the requested API version (e.g. "v1").
	HeaderAPIVersion = "X-API-Version"

	// HeaderIdempotencyKey is echoed back on create responses.
	HeaderIdempotencyKey = "X-Idempotency-Key"

	// W3C Trace Context headers — propagated by OpenTelemetry instrumentation.
	HeaderTraceParent = "traceparent"
	HeaderTraceState  = "tracestate"
)

// ── API Version ───────────────────────────────────────────────────────

const (
	APIVersionV1    = "v1"
	CurrentVersion  = APIVersionV1
	APIPathPrefixV1 = "/api/v1"
)
