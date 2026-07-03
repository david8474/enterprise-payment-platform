// HTTP Interface Layer — complete rewrite of payment_handler.go
// Changes from original:
//   1. Validates all inputs with internal/validator (returns RFC 7807 errors)
//   2. Reads merchant identity from Gin context (set by InterServiceAuth)
//   3. Responds with ProblemDetail on every error path
//   4. Propagates OTel span attributes (payment_id, merchant_id, amount)
//   5. ListPayments endpoint with pagination
//   6. Refund endpoint via domain state machine
//   7. All timestamps include updated_at and completed_at
package interfaces

import (
	"net/http"
	"strconv"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.uber.org/zap"

	"github.com/payment-platform/payment-service/internal/application"
	"github.com/payment-platform/payment-service/internal/contract"
	"github.com/payment-platform/payment-service/internal/domain"
	"github.com/payment-platform/payment-service/internal/middleware"
	"github.com/payment-platform/payment-service/internal/validator"
)

var tracer = otel.Tracer("payment-service/handler")

type PaymentHandler struct {
	svc    *application.PaymentService
	logger *zap.Logger
}

func NewPaymentHandler(svc *application.PaymentService, logger *zap.Logger) *PaymentHandler {
	return &PaymentHandler{svc: svc, logger: logger}
}

// ── Response mapping ──────────────────────────────────────────────────

func toResponse(p *domain.Payment) contract.PaymentResponse {
	resp := contract.PaymentResponse{
		ID:             p.ID.String(),
		MerchantID:     p.MerchantID.String(),
		CustomerID:     p.CustomerID.String(),
		Amount:         p.Amount.Amount.String(),
		Currency:       p.Amount.Currency,
		Method:         string(p.Method),
		Status:         string(p.Status),
		IdempotencyKey: p.IdempotencyKey,
		Description:    p.Description,
		CreatedAt:      p.CreatedAt.Format("2006-01-02T15:04:05Z"),
		UpdatedAt:      p.UpdatedAt.Format("2006-01-02T15:04:05Z"),
		FailureReason:  p.FailureReason,
	}
	if p.CompletedAt != nil {
		resp.CompletedAt = p.CompletedAt.Format("2006-01-02T15:04:05Z")
	}
	return resp
}

// ── POST /api/v1/payments ─────────────────────────────────────────────

func (h *PaymentHandler) CreatePayment(c *gin.Context) {
	ctx, span := tracer.Start(c.Request.Context(), "CreatePayment")
	defer span.End()

	merchantID, ok := middleware.GetMerchantID(c)
	if !ok {
		problemResponse(c, http.StatusUnauthorized,
			"https://errors.payment-platform.io/unauthorized",
			"Unauthorized", "Valid merchant identity required")
		return
	}

	var req contract.CreatePaymentRequest
	if err := c.ShouldBindJSON(&req); err != nil {
		problemResponse(c, http.StatusBadRequest,
			"https://errors.payment-platform.io/invalid-request",
			"Bad Request", err.Error())
		return
	}

	// Deep validation via go-playground/validator
	if ve := validator.Validate(&req); ve != nil {
		c.AbortWithStatusJSON(http.StatusUnprocessableEntity, contract.ProblemDetail{
			Type:     "https://errors.payment-platform.io/validation-error",
			Title:    "Validation Error",
			Status:   http.StatusUnprocessableEntity,
			Detail:   "One or more fields failed validation",
			Instance: c.Request.URL.Path,
			Extensions: map[string]any{
				"violations": ve.Violations,
				"request_id": middleware.GetRequestID(c),
			},
		})
		return
	}

	customerID, err := uuid.Parse(req.CustomerID)
	if err != nil {
		problemResponse(c, http.StatusBadRequest,
			"https://errors.payment-platform.io/invalid-uuid",
			"Invalid UUID", "customer_id must be a valid UUID")
		return
	}

	span.SetAttributes(
		attribute.String("merchant.id", merchantID.String()),
		attribute.String("payment.amount", req.Amount),
		attribute.String("payment.currency", req.Currency),
		attribute.String("payment.method", req.Method),
	)

	cmd := application.CreatePaymentCommand{
		MerchantID:     merchantID,
		CustomerID:     customerID,
		Amount:         req.Amount,
		Currency:       req.Currency,
		Method:         domain.PaymentMethod(req.Method),
		IdempotencyKey: req.IdempotencyKey,
		Description:    req.Description,
	}

	payment, err := h.svc.CreatePayment(ctx, cmd)
	if err != nil {
		h.logger.Error("create_payment_failed",
			zap.Error(err),
			zap.String("merchant_id", merchantID.String()),
			zap.String("idempotency_key", req.IdempotencyKey),
		)
		problemResponse(c, http.StatusInternalServerError,
			"https://errors.payment-platform.io/internal-error",
			"Internal Server Error", err.Error())
		return
	}

	span.SetAttributes(attribute.String("payment.id", payment.ID.String()))
	c.Header(contract.HeaderIdempotencyKey, payment.IdempotencyKey)
	c.JSON(http.StatusCreated, toResponse(payment))
}

// ── GET /api/v1/payments/:id ──────────────────────────────────────────

func (h *PaymentHandler) GetPayment(c *gin.Context) {
	ctx, span := tracer.Start(c.Request.Context(), "GetPayment")
	defer span.End()

	id, err := uuid.Parse(c.Param("id"))
	if err != nil {
		problemResponse(c, http.StatusBadRequest,
			"https://errors.payment-platform.io/invalid-uuid",
			"Invalid UUID", "payment id must be a valid UUID")
		return
	}
	span.SetAttributes(attribute.String("payment.id", id.String()))

	payment, err := h.svc.GetPayment(ctx, id)
	if err != nil {
		problemResponse(c, http.StatusNotFound,
			"https://errors.payment-platform.io/not-found",
			"Not Found", "payment not found")
		return
	}

	c.JSON(http.StatusOK, toResponse(payment))
}

// ── GET /api/v1/payments ──────────────────────────────────────────────

func (h *PaymentHandler) ListPayments(c *gin.Context) {
	ctx, span := tracer.Start(c.Request.Context(), "ListPayments")
	defer span.End()

	merchantID, ok := middleware.GetMerchantID(c)
	if !ok {
		problemResponse(c, http.StatusUnauthorized,
			"https://errors.payment-platform.io/unauthorized",
			"Unauthorized", "Valid merchant identity required")
		return
	}

	page, _ := strconv.Atoi(c.DefaultQuery("page", "1"))
	pageSize, _ := strconv.Atoi(c.DefaultQuery("page_size", "20"))
	if page < 1 {
		page = 1
	}
	if pageSize < 1 || pageSize > 100 {
		pageSize = 20
	}
	offset := (page - 1) * pageSize

	payments, err := h.svc.ListPayments(ctx, merchantID, pageSize, offset)
	if err != nil {
		problemResponse(c, http.StatusInternalServerError,
			"https://errors.payment-platform.io/internal-error",
			"Internal Server Error", err.Error())
		return
	}

	data := make([]contract.PaymentResponse, len(payments))
	for i, p := range payments {
		data[i] = toResponse(p)
	}

	c.JSON(http.StatusOK, contract.ListPaymentsResponse{
		Data:     data,
		Total:    int64(len(data)),
		Page:     page,
		PageSize: pageSize,
		HasMore:  len(data) == pageSize,
	})
}

// ── POST /api/v1/payments/:id/complete ───────────────────────────────

func (h *PaymentHandler) CompletePayment(c *gin.Context) {
	ctx, span := tracer.Start(c.Request.Context(), "CompletePayment")
	defer span.End()

	id, err := uuid.Parse(c.Param("id"))
	if err != nil {
		problemResponse(c, http.StatusBadRequest,
			"https://errors.payment-platform.io/invalid-uuid",
			"Invalid UUID", "payment id must be a valid UUID")
		return
	}

	payment, err := h.svc.CompletePayment(ctx, id)
	if err != nil {
		problemResponse(c, http.StatusUnprocessableEntity,
			"https://errors.payment-platform.io/state-transition-error",
			"State Transition Error", err.Error())
		return
	}

	c.JSON(http.StatusOK, toResponse(payment))
}

// ── POST /api/v1/payments/:id/refund ─────────────────────────────────

func (h *PaymentHandler) RefundPayment(c *gin.Context) {
	ctx, span := tracer.Start(c.Request.Context(), "RefundPayment")
	defer span.End()

	id, err := uuid.Parse(c.Param("id"))
	if err != nil {
		problemResponse(c, http.StatusBadRequest,
			"https://errors.payment-platform.io/invalid-uuid",
			"Invalid UUID", "payment id must be a valid UUID")
		return
	}

	payment, err := h.svc.RefundPayment(ctx, id)
	if err != nil {
		problemResponse(c, http.StatusUnprocessableEntity,
			"https://errors.payment-platform.io/state-transition-error",
			"State Transition Error", err.Error())
		return
	}

	c.JSON(http.StatusOK, toResponse(payment))
}

// ── Route Registration ────────────────────────────────────────────────

// RegisterRoutes wires all versioned routes onto the Gin engine.
// All payment routes require inter-service authentication (InterServiceAuth).
func RegisterRoutes(r *gin.Engine, h *PaymentHandler, authMiddleware gin.HandlerFunc) {
	// v1 API group — all routes under /api/v1
	v1 := r.Group("/api/v1")
	v1.Use(authMiddleware) // auth applied to all v1 routes
	{
		payments := v1.Group("/payments")
		{
			payments.POST("", h.CreatePayment)
			payments.GET("", h.ListPayments)
			payments.GET("/:id", h.GetPayment)
			payments.POST("/:id/complete", h.CompletePayment)
			payments.POST("/:id/refund", h.RefundPayment)
		}
	}

	// Health probes are unauthenticated (K8s needs them without a token)
	r.GET("/health/live", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok", "service": "payment-service"})
	})
	r.GET("/health/ready", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok"})
	})
}

// ── Error helper ──────────────────────────────────────────────────────

func problemResponse(c *gin.Context, status int, problemType, title, detail string) {
	c.AbortWithStatusJSON(status, contract.ProblemDetail{
		Type:     problemType,
		Title:    title,
		Status:   status,
		Detail:   detail,
		Instance: c.Request.URL.Path,
		Extensions: map[string]any{
			"request_id": middleware.GetRequestID(c),
		},
	})
}
