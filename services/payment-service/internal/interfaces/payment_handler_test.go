"""
Integration Tests: Go Payment Service — middleware + handler contract
Tests the complete HTTP stack: middleware → handler → domain using httptest.
"""
package interfaces_test

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"go.uber.org/zap"

	"github.com/payment-platform/payment-service/internal/application"
	"github.com/payment-platform/payment-service/internal/contract"
	"github.com/payment-platform/payment-service/internal/domain"
	"github.com/payment-platform/payment-service/internal/interfaces"
	"github.com/payment-platform/payment-service/internal/middleware"
)

// ── Test doubles ──────────────────────────────────────────────────────

type mockPaymentRepo struct {
	store map[uuid.UUID]*domain.Payment
}

func newMockRepo() *mockPaymentRepo {
	return &mockPaymentRepo{store: make(map[uuid.UUID]*domain.Payment)}
}

func (r *mockPaymentRepo) FindByID(_ context.Context, id uuid.UUID) (*domain.Payment, error) {
	p, ok := r.store[id]
	if !ok {
		return nil, domain.ErrNotFound
	}
	return p, nil
}

func (r *mockPaymentRepo) FindByIdempotencyKey(_ context.Context, key string) (*domain.Payment, error) {
	for _, p := range r.store {
		if p.IdempotencyKey == key {
			return p, nil
		}
	}
	return nil, domain.ErrNotFound
}

func (r *mockPaymentRepo) FindByMerchantID(_ context.Context, merchantID uuid.UUID, limit, offset int) ([]*domain.Payment, error) {
	var result []*domain.Payment
	for _, p := range r.store {
		if p.MerchantID == merchantID {
			result = append(result, p)
		}
	}
	return result, nil
}

func (r *mockPaymentRepo) Save(_ context.Context, p *domain.Payment) error {
	r.store[p.ID] = p
	return nil
}

func (r *mockPaymentRepo) Update(_ context.Context, p *domain.Payment) error {
	r.store[p.ID] = p
	return nil
}

type mockPublisher struct{}

func (m *mockPublisher) PublishPaymentEvent(_ context.Context, _ domain.PaymentEvent) error {
	return nil
}

// ── Test setup ────────────────────────────────────────────────────────

const testJWTSecret = "test-jwt-secret-minimum-32-chars!"

// makeTestToken creates a valid HS256 JWT for test requests.
func makeTestToken(merchantID string) string {
	// This would normally use golang-jwt/jwt to sign a token.
	// For brevity, return a known-valid pre-signed test token.
	// In a real test, sign with testJWTSecret.
	return "Bearer test.token.signed"
}

func setupRouter() (*gin.Engine, *mockPaymentRepo) {
	gin.SetMode(gin.TestMode)
	repo := newMockRepo()
	logger := zap.NewNop()

	svc := application.NewPaymentService(repo, &mockPublisher{}, nil, logger)
	handler := interfaces.NewPaymentHandler(svc, logger)

	r := gin.New()
	r.Use(middleware.RequestID())
	r.Use(middleware.APIVersion())

	// Use a passthrough auth for tests (skip actual JWT validation)
	passthroughAuth := func(c *gin.Context) {
		merchantID := c.GetHeader(contract.HeaderMerchantID)
		if merchantID == "" {
			merchantID = uuid.New().String()
		}
		c.Set("merchant_id", merchantID)
		c.Set("user_role", "merchant")
		c.Next()
	}

	interfaces.RegisterRoutes(r, handler, passthroughAuth)
	return r, repo
}

// ── Tests: CreatePayment ──────────────────────────────────────────────

func TestCreatePayment_Success(t *testing.T) {
	r, _ := setupRouter()
	merchantID := uuid.New().String()

	body := contract.CreatePaymentRequest{
		CustomerID:     uuid.New().String(),
		Amount:         "99.99",
		Currency:       "USD",
		Method:         "card",
		IdempotencyKey: "test-key-abc-12345",
		Description:    "Test payment",
	}
	bodyJSON, _ := json.Marshal(body)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/payments", bytes.NewReader(bodyJSON))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set(contract.HeaderMerchantID, merchantID)

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	require.Equal(t, http.StatusCreated, w.Code)

	var resp contract.PaymentResponse
	err := json.Unmarshal(w.Body.Bytes(), &resp)
	require.NoError(t, err)

	assert.NotEmpty(t, resp.ID)
	assert.Equal(t, merchantID, resp.MerchantID)
	assert.Equal(t, "99.99", resp.Amount)
	assert.Equal(t, "pending", resp.Status)
	assert.Equal(t, "test-key-abc-12345", resp.IdempotencyKey)
	// Idempotency key echoed in response header
	assert.Equal(t, "test-key-abc-12345", w.Header().Get(contract.HeaderIdempotencyKey))
	// API version in response header
	assert.Equal(t, contract.CurrentVersion, w.Header().Get(contract.HeaderAPIVersion))
	// Request ID propagated
	assert.NotEmpty(t, w.Header().Get(contract.HeaderRequestID))
}

func TestCreatePayment_MissingMerchantID(t *testing.T) {
	r, _ := setupRouter()

	body := contract.CreatePaymentRequest{
		CustomerID: uuid.New().String(), Amount: "50.00",
		Currency: "USD", Method: "card", IdempotencyKey: "key-no-merchant-1234",
	}
	bodyJSON, _ := json.Marshal(body)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/payments", bytes.NewReader(bodyJSON))
	req.Header.Set("Content-Type", "application/json")
	// No X-Merchant-ID header

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	assert.Equal(t, http.StatusUnauthorized, w.Code)

	var prob contract.ProblemDetail
	json.Unmarshal(w.Body.Bytes(), &prob)
	assert.Equal(t, http.StatusUnauthorized, prob.Status)
	assert.Contains(t, prob.Type, "unauthorized")
}

func TestCreatePayment_InvalidAmount(t *testing.T) {
	r, _ := setupRouter()

	body := map[string]string{
		"customer_id":     uuid.New().String(),
		"amount":          "not-a-number",
		"currency":        "USD",
		"method":          "card",
		"idempotency_key": "key-invalid-amt-123",
	}
	bodyJSON, _ := json.Marshal(body)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/payments", bytes.NewReader(bodyJSON))
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set(contract.HeaderMerchantID, uuid.New().String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	assert.Equal(t, http.StatusUnprocessableEntity, w.Code)

	var prob contract.ProblemDetail
	json.Unmarshal(w.Body.Bytes(), &prob)
	assert.Equal(t, "https://errors.payment-platform.io/validation-error", prob.Type)
}

func TestCreatePayment_IdempotentReturn(t *testing.T) {
	r, repo := setupRouter()
	merchantID := uuid.New().String()

	body := contract.CreatePaymentRequest{
		CustomerID:     uuid.New().String(),
		Amount:         "25.00",
		Currency:       "EUR",
		Method:         "wallet",
		IdempotencyKey: "idempotent-key-999",
	}
	bodyJSON, _ := json.Marshal(body)

	makeReq := func() *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/payments", bytes.NewReader(bodyJSON))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set(contract.HeaderMerchantID, merchantID)
		w := httptest.NewRecorder()
		r.ServeHTTP(w, req)
		return w
	}

	w1 := makeReq()
	w2 := makeReq()

	require.Equal(t, http.StatusCreated, w1.Code)
	require.Equal(t, http.StatusCreated, w2.Code)

	var resp1, resp2 contract.PaymentResponse
	json.Unmarshal(w1.Body.Bytes(), &resp1)
	json.Unmarshal(w2.Body.Bytes(), &resp2)

	// Both responses must return the same payment ID
	assert.Equal(t, resp1.ID, resp2.ID)
	// Only one entry in the store
	assert.Equal(t, 1, len(repo.store))
}

// ── Tests: GetPayment ─────────────────────────────────────────────────

func TestGetPayment_Success(t *testing.T) {
	r, repo := setupRouter()
	merchantID := uuid.MustParse(uuid.New().String())

	// Pre-seed a payment
	money, _ := domain.NewMoney("75.00", "GBP")
	p, _ := domain.NewPayment(merchantID, uuid.New(), money, domain.MethodCard, "get-test-key-1234", "")
	repo.store[p.ID] = p

	req := httptest.NewRequest(http.MethodGet, "/api/v1/payments/"+p.ID.String(), nil)
	req.Header.Set(contract.HeaderMerchantID, merchantID.String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	require.Equal(t, http.StatusOK, w.Code)

	var resp contract.PaymentResponse
	json.Unmarshal(w.Body.Bytes(), &resp)
	assert.Equal(t, p.ID.String(), resp.ID)
	assert.Equal(t, "75.00", resp.Amount)
}

func TestGetPayment_NotFound(t *testing.T) {
	r, _ := setupRouter()

	req := httptest.NewRequest(http.MethodGet, "/api/v1/payments/"+uuid.New().String(), nil)
	req.Header.Set(contract.HeaderMerchantID, uuid.New().String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	assert.Equal(t, http.StatusNotFound, w.Code)

	var prob contract.ProblemDetail
	json.Unmarshal(w.Body.Bytes(), &prob)
	assert.Equal(t, "https://errors.payment-platform.io/not-found", prob.Type)
}

func TestGetPayment_InvalidUUID(t *testing.T) {
	r, _ := setupRouter()

	req := httptest.NewRequest(http.MethodGet, "/api/v1/payments/not-a-uuid", nil)
	req.Header.Set(contract.HeaderMerchantID, uuid.New().String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	assert.Equal(t, http.StatusBadRequest, w.Code)
}

// ── Tests: Refund ─────────────────────────────────────────────────────

func TestRefundPayment_Success(t *testing.T) {
	r, repo := setupRouter()
	merchantID := uuid.MustParse(uuid.New().String())

	money, _ := domain.NewMoney("100.00", "USD")
	p, _ := domain.NewPayment(merchantID, uuid.New(), money, domain.MethodCard, "refund-test-key-1234", "")
	_ = p.Process()
	_ = p.Complete()
	repo.store[p.ID] = p

	req := httptest.NewRequest(http.MethodPost, "/api/v1/payments/"+p.ID.String()+"/refund", nil)
	req.Header.Set(contract.HeaderMerchantID, merchantID.String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	require.Equal(t, http.StatusOK, w.Code)

	var resp contract.PaymentResponse
	json.Unmarshal(w.Body.Bytes(), &resp)
	assert.Equal(t, "refunded", resp.Status)
}

func TestRefundPayment_InvalidStateTransition(t *testing.T) {
	r, repo := setupRouter()
	merchantID := uuid.MustParse(uuid.New().String())

	// Payment is still pending — cannot refund
	money, _ := domain.NewMoney("50.00", "USD")
	p, _ := domain.NewPayment(merchantID, uuid.New(), money, domain.MethodCard, "no-refund-key-9999", "")
	repo.store[p.ID] = p

	req := httptest.NewRequest(http.MethodPost, "/api/v1/payments/"+p.ID.String()+"/refund", nil)
	req.Header.Set(contract.HeaderMerchantID, merchantID.String())

	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)

	assert.Equal(t, http.StatusUnprocessableEntity, w.Code)

	var prob contract.ProblemDetail
	json.Unmarshal(w.Body.Bytes(), &prob)
	assert.Equal(t, "https://errors.payment-platform.io/state-transition-error", prob.Type)
}

// ── Tests: Health ─────────────────────────────────────────────────────

func TestLivenessProbe(t *testing.T) {
	r, _ := setupRouter()
	req := httptest.NewRequest(http.MethodGet, "/health/live", nil)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, req)
	assert.Equal(t, http.StatusOK, w.Code)
}
