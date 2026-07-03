// Infrastructure Adapter: PostgreSQL Payment Repository
// Implements domain.PaymentRepository using pgx (direct SQL, no ORM overhead).
// Go prefers explicit SQL over ORM for performance-critical financial paths.
package infrastructure

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/shopspring/decimal"

	"github.com/payment-platform/payment-service/internal/domain"
)

type PostgresPaymentRepository struct {
	pool *pgxpool.Pool
}

func NewPostgresPaymentRepository(pool *pgxpool.Pool) *PostgresPaymentRepository {
	return &PostgresPaymentRepository{pool: pool}
}

func (r *PostgresPaymentRepository) FindByID(ctx context.Context, id uuid.UUID) (*domain.Payment, error) {
	const q = `
		SELECT id, merchant_id, customer_id, amount, currency, method,
		       status, idempotency_key, description, metadata,
		       created_at, updated_at, completed_at, failure_reason
		FROM payments WHERE id = $1`

	row := r.pool.QueryRow(ctx, q, id)
	return r.scanPayment(row)
}

func (r *PostgresPaymentRepository) FindByIdempotencyKey(ctx context.Context, key string) (*domain.Payment, error) {
	const q = `
		SELECT id, merchant_id, customer_id, amount, currency, method,
		       status, idempotency_key, description, metadata,
		       created_at, updated_at, completed_at, failure_reason
		FROM payments WHERE idempotency_key = $1`

	row := r.pool.QueryRow(ctx, q, key)
	p, err := r.scanPayment(row)
	if err != nil {
		return nil, err
	}
	return p, nil
}

func (r *PostgresPaymentRepository) FindByMerchantID(ctx context.Context, merchantID uuid.UUID, limit, offset int) ([]*domain.Payment, error) {
	const q = `
		SELECT id, merchant_id, customer_id, amount, currency, method,
		       status, idempotency_key, description, metadata,
		       created_at, updated_at, completed_at, failure_reason
		FROM payments WHERE merchant_id = $1
		ORDER BY created_at DESC LIMIT $2 OFFSET $3`

	rows, err := r.pool.Query(ctx, q, merchantID, limit, offset)
	if err != nil {
		return nil, fmt.Errorf("query payments: %w", err)
	}
	defer rows.Close()

	var payments []*domain.Payment
	for rows.Next() {
		p, err := r.scanPayment(rows)
		if err != nil {
			return nil, err
		}
		payments = append(payments, p)
	}
	return payments, rows.Err()
}

func (r *PostgresPaymentRepository) Save(ctx context.Context, p *domain.Payment) error {
	metadataJSON, _ := json.Marshal(p.Metadata)
	const q = `
		INSERT INTO payments
		  (id, merchant_id, customer_id, amount, currency, method,
		   status, idempotency_key, description, metadata, created_at, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)`

	_, err := r.pool.Exec(ctx, q,
		p.ID, p.MerchantID, p.CustomerID,
		p.Amount.Amount.String(), p.Amount.Currency,
		string(p.Method), string(p.Status),
		p.IdempotencyKey, p.Description, metadataJSON,
		p.CreatedAt, p.UpdatedAt,
	)
	return err
}

func (r *PostgresPaymentRepository) Update(ctx context.Context, p *domain.Payment) error {
	const q = `
		UPDATE payments
		SET status = $1, updated_at = $2, completed_at = $3, failure_reason = $4
		WHERE id = $5`

	_, err := r.pool.Exec(ctx, q,
		string(p.Status), p.UpdatedAt, p.CompletedAt, p.FailureReason, p.ID,
	)
	return err
}

// scanPayment maps a pgx row to a domain.Payment entity (anti-corruption layer).
type scanner interface {
	Scan(dest ...any) error
}

func (r *PostgresPaymentRepository) scanPayment(row scanner) (*domain.Payment, error) {
	var (
		id, merchantID, customerID uuid.UUID
		amountStr, currency        string
		method, status             string
		idempotencyKey, desc       string
		metadataJSON               []byte
		createdAt, updatedAt       time.Time
		completedAt                *time.Time
		failureReason              string
	)

	err := row.Scan(
		&id, &merchantID, &customerID,
		&amountStr, &currency, &method, &status,
		&idempotencyKey, &desc, &metadataJSON,
		&createdAt, &updatedAt, &completedAt, &failureReason,
	)
	if err != nil {
		return nil, fmt.Errorf("scan payment row: %w", err)
	}

	amount, _ := decimal.NewFromString(amountStr)
	var metadata map[string]string
	_ = json.Unmarshal(metadataJSON, &metadata)

	return &domain.Payment{
		ID:             id,
		MerchantID:     merchantID,
		CustomerID:     customerID,
		Amount:         domain.Money{Amount: amount, Currency: currency},
		Method:         domain.PaymentMethod(method),
		Status:         domain.PaymentStatus(status),
		IdempotencyKey: idempotencyKey,
		Description:    desc,
		Metadata:       metadata,
		CreatedAt:      createdAt,
		UpdatedAt:      updatedAt,
		CompletedAt:    completedAt,
		FailureReason:  failureReason,
	}, nil
}
