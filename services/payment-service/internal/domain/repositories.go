// Domain Repository Interface
// Dependency Inversion: application layer depends on this interface;
// infrastructure provides the PostgreSQL implementation.
package domain

import (
	"context"

	"github.com/google/uuid"
)

// PaymentRepository is the port for payment persistence.
type PaymentRepository interface {
	// FindByID retrieves a payment by its primary key.
	FindByID(ctx context.Context, id uuid.UUID) (*Payment, error)

	// FindByIdempotencyKey ensures exactly-once semantics on payment creation.
	FindByIdempotencyKey(ctx context.Context, key string) (*Payment, error)

	// FindByMerchantID returns paginated payments for a merchant.
	FindByMerchantID(ctx context.Context, merchantID uuid.UUID, limit, offset int) ([]*Payment, error)

	// Save persists a new payment (INSERT).
	Save(ctx context.Context, payment *Payment) error

	// Update persists state changes to an existing payment (UPDATE).
	Update(ctx context.Context, payment *Payment) error
}

// EventPublisher is the port for publishing domain events to Kafka.
// Publishing domain events decouples the notification service from the payment service.
type EventPublisher interface {
	PublishPaymentEvent(ctx context.Context, event PaymentEvent) error
}

// PaymentEvent represents a domain event emitted after a state change.
type PaymentEvent struct {
	EventID    uuid.UUID
	EventType  string // "payment.completed", "payment.failed", etc.
	PaymentID  uuid.UUID
	MerchantID uuid.UUID
	CustomerID uuid.UUID
	Amount     string
	Currency   string
	OccurredAt string
}

// IdempotencyStore is the port for Redis-backed idempotency key checking.
type IdempotencyStore interface {
	// Set stores the idempotency key with TTL; returns false if already set.
	Set(ctx context.Context, key string, paymentID uuid.UUID) (bool, error)
	Get(ctx context.Context, key string) (uuid.UUID, error)
}
