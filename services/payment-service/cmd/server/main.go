// cmd/server/main.go — Complete rewrite wiring new middleware stack + tracing
package main

import (
	"context"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"

	"github.com/payment-platform/payment-service/internal/application"
	"github.com/payment-platform/payment-service/internal/infrastructure"
	"github.com/payment-platform/payment-service/internal/interfaces"
	"github.com/payment-platform/payment-service/internal/middleware"
	"github.com/payment-platform/payment-service/internal/tracing"
)

func main() {
	logger := buildLogger()
	defer logger.Sync() //nolint:errcheck

	cfg := loadConfig()

	// ── OpenTelemetry Tracer (init before anything else) ────────────
	ctx := context.Background()
	shutdownTracer, err := tracing.InitTracer(ctx,
		cfg.ServiceName,
		cfg.ServiceVersion,
		cfg.OTLPEndpoint,
	)
	if err != nil {
		logger.Warn("tracing init failed — continuing without traces", zap.Error(err))
	} else {
		defer func() { _ = shutdownTracer(ctx) }()
	}

	// ── Database connection pool ─────────────────────────────────────
	pool, err := pgxpool.New(ctx, cfg.DatabaseURL)
	if err != nil {
		logger.Fatal("failed to connect to postgres", zap.Error(err))
	}
	defer pool.Close()

	if err := pool.Ping(ctx); err != nil {
		logger.Fatal("postgres ping failed", zap.Error(err))
	}
	logger.Info("postgres connected")

	// ── Infrastructure Adapters ──────────────────────────────────────
	paymentRepo := infrastructure.NewPostgresPaymentRepository(pool)
	eventPublisher := infrastructure.NewKafkaEventPublisher(cfg.KafkaBrokers, cfg.KafkaTopic, logger)
	defer eventPublisher.Close() //nolint:errcheck

	// ── Application Service ──────────────────────────────────────────
	paymentSvc := application.NewPaymentService(paymentRepo, eventPublisher, nil, logger)

	// ── HTTP Router ──────────────────────────────────────────────────
	if !cfg.Debug {
		gin.SetMode(gin.ReleaseMode)
	}

	router := gin.New()

	// Middleware stack — order matters: outermost runs first
	router.Use(
		middleware.Recovery(logger),                       // 1. catch panics first
		middleware.RequestID(),                            // 2. assign request ID
		middleware.OTelTracing(cfg.ServiceName),           // 3. start span (needs requestID)
		middleware.StructuredLogger(logger),               // 4. log after handler completes
		middleware.APIVersion(),                           // 5. echo API version header
	)

	// Prometheus metrics (unauthenticated — scrape endpoint)
	router.GET("/metrics", gin.WrapH(promhttp.Handler()))

	// Auth middleware applied only to /api/v1 routes (see RegisterRoutes)
	authMiddleware := middleware.InterServiceAuth(cfg.JWTSecret)

	handler := interfaces.NewPaymentHandler(paymentSvc, logger)
	interfaces.RegisterRoutes(router, handler, authMiddleware)

	// ── HTTP Server with graceful shutdown ───────────────────────────
	srv := &http.Server{
		Addr:         fmt.Sprintf(":%s", cfg.Port),
		Handler:      router,
		ReadTimeout:  15 * time.Second,
		WriteTimeout: 30 * time.Second,
		IdleTimeout:  60 * time.Second,
		// Maximum header bytes — prevents header injection attacks
		MaxHeaderBytes: 1 << 20, // 1 MB
	}

	go func() {
		logger.Info("payment service starting",
			zap.String("port", cfg.Port),
			zap.String("env", cfg.Environment),
		)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			logger.Fatal("server error", zap.Error(err))
		}
	}()

	// Graceful shutdown — wait for SIGTERM/SIGINT (K8s sends SIGTERM on pod deletion)
	quit := make(chan os.Signal, 1)
	signal.Notify(quit, syscall.SIGINT, syscall.SIGTERM)
	sig := <-quit

	logger.Info("shutdown signal received", zap.String("signal", sig.String()))

	// Give in-flight requests 30 seconds to complete
	shutCtx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	if err := srv.Shutdown(shutCtx); err != nil {
		logger.Error("server forced to shutdown", zap.Error(err))
	}
	logger.Info("payment service exited cleanly")
}

// ── Logger ───────────────────────────────────────────────────────────

func buildLogger() *zap.Logger {
	cfg := zap.NewProductionConfig()
	cfg.EncoderConfig.TimeKey = "timestamp"
	cfg.EncoderConfig.EncodeTime = zapcore.ISO8601TimeEncoder
	cfg.EncoderConfig.MessageKey = "message"
	cfg.EncoderConfig.LevelKey = "level"
	cfg.EncoderConfig.CallerKey = "caller"
	cfg.OutputPaths = []string{"stdout"}
	l, err := cfg.Build(zap.WithCaller(true))
	if err != nil {
		panic(err)
	}
	return l
}

// ── Config ───────────────────────────────────────────────────────────

type Config struct {
	Port           string
	ServiceName    string
	ServiceVersion string
	Environment    string
	DatabaseURL    string
	KafkaBrokers   []string
	KafkaTopic     string
	JWTSecret      string
	OTLPEndpoint   string
	Debug          bool
}

func loadConfig() Config {
	brokers := getEnv("KAFKA_BROKERS", "kafka:9092")
	return Config{
		Port:           getEnv("PORT", "8080"),
		ServiceName:    getEnv("SERVICE_NAME", "payment-service"),
		ServiceVersion: getEnv("SERVICE_VERSION", "1.0.0"),
		Environment:    getEnv("ENVIRONMENT", "production"),
		DatabaseURL:    getEnv("DATABASE_URL", "postgres://postgres:secret@localhost:5432/payment_db"),
		KafkaBrokers:   strings.Split(brokers, ","),
		KafkaTopic:     getEnv("KAFKA_TOPIC", "payment-events"),
		JWTSecret:      getEnv("JWT_SECRET_KEY", ""),
		OTLPEndpoint:   getEnv("OTEL_EXPORTER_OTLP_ENDPOINT", "jaeger:4318"),
		Debug:          getEnv("DEBUG", "false") == "true",
	}
}

func getEnv(key, fallback string) string {
	if v, ok := os.LookupEnv(key); ok {
		return v
	}
	return fallback
}
