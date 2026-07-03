// Infrastructure Adapter: Kafka Event Publisher
// Implements domain.EventPublisher. Kafka provides durable, replayable event streams.
// The payment service publishes; notification/analytics services subscribe.
package infrastructure

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/segmentio/kafka-go"
	"go.uber.org/zap"

	"github.com/payment-platform/payment-service/internal/domain"
)

type KafkaEventPublisher struct {
	writer *kafka.Writer
	logger *zap.Logger
}

func NewKafkaEventPublisher(brokers []string, topic string, logger *zap.Logger) *KafkaEventPublisher {
	writer := &kafka.Writer{
		Addr:         kafka.TCP(brokers...),
		Topic:        topic,
		Balancer:     &kafka.LeastBytes{}, // distribute load across partitions
		BatchTimeout: 10 * time.Millisecond,
		RequiredAcks: kafka.RequireAll, // acks from all in-sync replicas for durability
		Async:        false,            // sync for guaranteed delivery
	}
	return &KafkaEventPublisher{writer: writer, logger: logger}
}

func (p *KafkaEventPublisher) PublishPaymentEvent(ctx context.Context, event domain.PaymentEvent) error {
	payload, err := json.Marshal(event)
	if err != nil {
		return fmt.Errorf("marshal event: %w", err)
	}

	msg := kafka.Message{
		Key:   []byte(event.PaymentID.String()), // partition by payment ID for ordering
		Value: payload,
		Headers: []kafka.Header{
			{Key: "event-type", Value: []byte(event.EventType)},
			{Key: "trace-id", Value: []byte(event.EventID.String())},
		},
	}

	if err := p.writer.WriteMessages(ctx, msg); err != nil {
		p.logger.Error("failed to publish kafka event",
			zap.String("event_type", event.EventType),
			zap.Error(err),
		)
		return fmt.Errorf("kafka write: %w", err)
	}

	p.logger.Info("event published",
		zap.String("event_type", event.EventType),
		zap.String("payment_id", event.PaymentID.String()),
	)
	return nil
}

func (p *KafkaEventPublisher) Close() error {
	return p.writer.Close()
}
