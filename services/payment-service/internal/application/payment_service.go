// Application Use Case — extended with ListPayments and RefundPayment
// Adds the two new use cases required by the updated handler.
package application

import (
	"context"
	"errors"
	"fmt"

	"github.com/google/uuid"
	"go.uber.org/zap"

	"github.com/payment-platform/payment-service/internal/domain"
)

type CreatePaymentCommand struct {
	MerchantID     uuid.UUID
	CustomerID     uuid.UUID
	Amount         string
	Currency       string
	Method         domain.PaymentMethod
	IdempotencyKey string
	Description    string
}

type PaymentService struct {
	repo        domain.PaymentRepository
	publisher   domain.EventPublisher
	idempotency domain.IdempotencyStore
	logger      *zap.Logger
}

func NewPaymentService(
	repo domain.PaymentRepository,
	publisher domain.EventPublisher,
	idempotency domain.IdempotencyStore,
	logger *zap.Logger,
) *PaymentService {
	return &PaymentService{
		repo:        repo,
		publisher:   publisher,
		idempotency: idempotency,
		logger:      logger,
	}
}

// CreatePayment implements exactly-once payment creation.
func (s *PaymentService) CreatePayment(ctx context.Context, cmd CreatePaymentCommand) (*domain.Payment, error) {
	existing, err := s.repo.FindByIdempotencyKey(ctx, cmd.IdempotencyKey)
	if err == nil && existing != nil {
		s.logger.Info("idempotent_payment_return",
			zap.String("idempotency_key", cmd.IdempotencyKey),
			zap.String("payment_id", existing.ID.String()),
		)
		return existing, nil
	}

	money, err := domain.NewMoney(cmd.Amount, cmd.Currency)
	if err != nil {
		return nil, fmt.Errorf("invalid money: %w", err)
	}

	payment, err := domain.NewPayment(
		cmd.MerchantID, cmd.CustomerID,
		money, cmd.Method,
		cmd.IdempotencyKey, cmd.Description,
	)
	if err != nil {
		return nil, fmt.Errorf("domain error: %w", err)
	}

	if err := s.repo.Save(ctx, payment); err != nil {
		return nil, fmt.Errorf("save payment: %w", err)
	}

	s.publishEvent(ctx, "payment.created", payment)
	s.logger.Info("payment_created",
		zap.String("payment_id", payment.ID.String()),
		zap.String("amount", payment.Amount.Amount.String()),
		zap.String("currency", payment.Amount.Currency),
	)
	return payment, nil
}

// GetPayment retrieves a single payment by ID.
func (s *PaymentService) GetPayment(ctx context.Context, id uuid.UUID) (*domain.Payment, error) {
	p, err := s.repo.FindByID(ctx, id)
	if err != nil {
		return nil, errors.New("payment not found")
	}
	return p, nil
}

// ListPayments returns paginated payments for a merchant.
func (s *PaymentService) ListPayments(ctx context.Context, merchantID uuid.UUID, limit, offset int) ([]*domain.Payment, error) {
	return s.repo.FindByMerchantID(ctx, merchantID, limit, offset)
}

// ProcessPayment transitions pending → processing.
func (s *PaymentService) ProcessPayment(ctx context.Context, paymentID uuid.UUID) (*domain.Payment, error) {
	p, err := s.repo.FindByID(ctx, paymentID)
	if err != nil {
		return nil, fmt.Errorf("payment not found: %w", err)
	}
	if err := p.Process(); err != nil {
		return nil, fmt.Errorf("state transition: %w", err)
	}
	if err := s.repo.Update(ctx, p); err != nil {
		return nil, fmt.Errorf("update payment: %w", err)
	}
	return p, nil
}

// CompletePayment transitions processing → completed.
func (s *PaymentService) CompletePayment(ctx context.Context, paymentID uuid.UUID) (*domain.Payment, error) {
	p, err := s.repo.FindByID(ctx, paymentID)
	if err != nil {
		return nil, fmt.Errorf("payment not found: %w", err)
	}
	if err := p.Complete(); err != nil {
		return nil, fmt.Errorf("state transition: %w", err)
	}
	if err := s.repo.Update(ctx, p); err != nil {
		return nil, fmt.Errorf("update payment: %w", err)
	}
	s.publishEvent(ctx, "payment.completed", p)
	return p, nil
}

// RefundPayment transitions completed → refunded.
func (s *PaymentService) RefundPayment(ctx context.Context, paymentID uuid.UUID) (*domain.Payment, error) {
	p, err := s.repo.FindByID(ctx, paymentID)
	if err != nil {
		return nil, fmt.Errorf("payment not found: %w", err)
	}
	if err := p.Refund(); err != nil {
		return nil, fmt.Errorf("state transition: %w", err)
	}
	if err := s.repo.Update(ctx, p); err != nil {
		return nil, fmt.Errorf("update payment: %w", err)
	}
	s.publishEvent(ctx, "payment.refunded", p)
	return p, nil
}

// publishEvent publishes a domain event; logs and continues on failure (non-fatal).
func (s *PaymentService) publishEvent(ctx context.Context, eventType string, p *domain.Payment) {
	event := domain.PaymentEvent{
		EventID:    uuid.New(),
		EventType:  eventType,
		PaymentID:  p.ID,
		MerchantID: p.MerchantID,
		CustomerID: p.CustomerID,
		Amount:     p.Amount.Amount.String(),
		Currency:   p.Amount.Currency,
		OccurredAt: p.UpdatedAt.String(),
	}
	if err := s.publisher.PublishPaymentEvent(ctx, event); err != nil {
		s.logger.Warn("event_publish_failed",
			zap.String("event_type", eventType),
			zap.String("payment_id", p.ID.String()),
			zap.Error(err),
		)
	}
}
