// Package domain - Payment Aggregate Root
// Clean Architecture: domain knows nothing outside itself.
// DDD: Payment is the aggregate root; Money is a value object.
package domain

import (
	"errors"
	"time"

	"github.com/google/uuid"
	"github.com/shopspring/decimal"
)

// PaymentStatus represents the state machine of a payment lifecycle.
type PaymentStatus string

const (
	StatusPending    PaymentStatus = "pending"
	StatusProcessing PaymentStatus = "processing"
	StatusCompleted  PaymentStatus = "completed"
	StatusFailed     PaymentStatus = "failed"
	StatusRefunded   PaymentStatus = "refunded"
)

// PaymentMethod enumerates supported payment rails.
type PaymentMethod string

const (
	MethodCard         PaymentMethod = "card"
	MethodBankTransfer PaymentMethod = "bank_transfer"
	MethodWallet       PaymentMethod = "wallet"
)

// Money is an immutable Value Object (currency + amount).
// Using decimal.Decimal prevents floating-point rounding errors in financial math.
type Money struct {
	Amount   decimal.Decimal
	Currency string // ISO 4217 (USD, EUR, GBP)
}

func NewMoney(amount string, currency string) (Money, error) {
	d, err := decimal.NewFromString(amount)
	if err != nil {
		return Money{}, errors.New("invalid amount format")
	}
	if d.IsNegative() {
		return Money{}, errors.New("amount must be non-negative")
	}
	if len(currency) != 3 {
		return Money{}, errors.New("currency must be ISO 4217 (3 chars)")
	}
	return Money{Amount: d, Currency: currency}, nil
}

// Payment is the Aggregate Root for the Payment bounded context.
type Payment struct {
	ID            uuid.UUID
	MerchantID    uuid.UUID
	CustomerID    uuid.UUID
	Amount        Money
	Method        PaymentMethod
	Status        PaymentStatus
	IdempotencyKey string // prevents duplicate charges on retry
	Description   string
	Metadata      map[string]string
	CreatedAt     time.Time
	UpdatedAt     time.Time
	CompletedAt   *time.Time
	FailureReason string
}

// NewPayment creates a Payment enforcing domain invariants.
func NewPayment(
	merchantID, customerID uuid.UUID,
	amount Money,
	method PaymentMethod,
	idempotencyKey, description string,
) (*Payment, error) {
	if idempotencyKey == "" {
		return nil, errors.New("idempotency key is required")
	}
	if amount.Amount.IsZero() {
		return nil, errors.New("payment amount must be greater than zero")
	}

	now := time.Now().UTC()
	return &Payment{
		ID:             uuid.New(),
		MerchantID:     merchantID,
		CustomerID:     customerID,
		Amount:         amount,
		Method:         method,
		IdempotencyKey: idempotencyKey,
		Description:    description,
		Status:         StatusPending,
		Metadata:       make(map[string]string),
		CreatedAt:      now,
		UpdatedAt:      now,
	}, nil
}

// --- Domain State Machine (business rules, not infrastructure) ----------

// Process transitions a pending payment to processing.
func (p *Payment) Process() error {
	if p.Status != StatusPending {
		return errors.New("only pending payments can be processed")
	}
	p.Status = StatusProcessing
	p.UpdatedAt = time.Now().UTC()
	return nil
}

// Complete marks the payment as completed.
func (p *Payment) Complete() error {
	if p.Status != StatusProcessing {
		return errors.New("only processing payments can be completed")
	}
	now := time.Now().UTC()
	p.Status = StatusCompleted
	p.CompletedAt = &now
	p.UpdatedAt = now
	return nil
}

// Fail marks the payment as failed with a reason.
func (p *Payment) Fail(reason string) error {
	if p.Status == StatusCompleted || p.Status == StatusRefunded {
		return errors.New("cannot fail a completed or refunded payment")
	}
	p.Status = StatusFailed
	p.FailureReason = reason
	p.UpdatedAt = time.Now().UTC()
	return nil
}

// Refund marks the payment as refunded.
func (p *Payment) Refund() error {
	if p.Status != StatusCompleted {
		return errors.New("only completed payments can be refunded")
	}
	p.Status = StatusRefunded
	p.UpdatedAt = time.Now().UTC()
	return nil
}
