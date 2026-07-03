payment-platform/
├── README.md
│
├── .github/
│   └── workflows/
│       └── ci-cd.yaml                     # GitHub Actions CI/CD pipeline
│
├── docker-compose.yml                     # Local dev: full topology
│
├── services/
│   │
│   ├── auth-service/                      # Python / FastAPI
│   │   ├── Dockerfile                     # Multi-stage, non-root
│   │   ├── requirements.txt
│   │   └── app/
│   │       ├── main.py                    # FastAPI app factory
│   │       ├── core/
│   │       │   └── config.py              # Pydantic Settings (12-factor)
│   │       ├── domain/                    # ◄ Layer 1: Domain (innermost)
│   │       │   ├── entities/
│   │       │   │   └── user.py            # Aggregate root, business rules
│   │       │   ├── value_objects/
│   │       │   │   └── token.py           # Immutable value object
│   │       │   ├── repositories/
│   │       │   │   └── user_repository.py # IUserRepository (interface/port)
│   │       │   └── exceptions.py          # Domain exceptions
│   │       ├── application/               # ◄ Layer 2: Application (use cases)
│   │       │   ├── services/
│   │       │   │   └── auth_service.py    # Use cases: register/login/refresh
│   │       │   └── ports/
│   │       │       ├── password_hasher.py # IPasswordHasher
│   │       │       ├── token_service.py   # ITokenService
│   │       │       └── token_blacklist.py # ITokenBlacklist
│   │       ├── infrastructure/            # ◄ Layer 3: Infrastructure (adapters)
│   │       │   ├── database/
│   │       │   │   ├── models.py          # SQLAlchemy ORM models
│   │       │   │   └── user_repository.py # PostgresUserRepository
│   │       │   ├── auth/
│   │       │   │   ├── bcrypt_password_hasher.py
│   │       │   │   └── jwt_token_service.py
│   │       │   └── cache/
│   │       │       └── redis_token_blacklist.py
│   │       └── interface/                 # ◄ Layer 4: Interface (HTTP)
│   │           ├── dependencies.py        # DI / Composition Root
│   │           └── routers/
│   │               └── auth_router.py     # FastAPI endpoints
│   │
│   └── payment-service/                   # Go / Gin
│       ├── Dockerfile                     # Multi-stage, scratch image
│       ├── go.mod
│       ├── cmd/
│       │   └── server/
│       │       └── main.go                # Composition Root + graceful shutdown
│       └── internal/
│           ├── domain/                    # ◄ Layer 1: Domain
│           │   ├── payment.go             # Aggregate root + state machine
│           │   └── repositories.go        # PaymentRepository interface
│           ├── application/               # ◄ Layer 2: Application
│           │   └── payment_service.go     # Use cases: create/process/complete
│           ├── infrastructure/            # ◄ Layer 3: Infrastructure
│           │   ├── postgres_payment_repo.go
│           │   └── kafka_publisher.go
│           └── interfaces/                # ◄ Layer 4: Interface
│               └── payment_handler.go     # Gin handlers + route registration
│
├── infrastructure/
│   ├── gateway/
│   │   └── kong.yaml                      # Kong declarative config (DB-less)
│   │
│   ├── db/
│   │   └── migrations/
│   │       ├── auth/
│   │       │   └── 001_create_users.sql   # Users table + check constraints
│   │       └── payment/
│   │           └── 001_create_payments.sql # Payments table + audit trigger
│   │
│   ├── k8s/
│   │   ├── auth-service/
│   │   │   └── deployment.yaml            # Deployment + Service + HPA
│   │   └── payment-service/
│   │       └── deployment.yaml            # Deployment + Service + HPA
│   │
│   ├── monitoring/
│   │   ├── prometheus.yaml                # Scrape configs for all services
│   │   ├── promtail-config.yaml           # Log shipper config
│   │   └── alerts/
│   │       └── payment_alerts.yaml        # SLO-based alerting rules
│   │
│   └── secrets/
│       ├── vault-policy.hcl               # Vault IAM policies (least privilege)
│       └── external-secrets.yaml          # K8s ExternalSecret → Vault sync
│
└── helm/
    └── payment-platform/
        ├── Chart.yaml                     # Dependencies: postgres, redis, kafka
        ├── values.yaml                    # Default production values
        └── templates/
            ├── _helpers.tpl               # Helm template helpers
            └── auth-service.yaml          # Templated Deployment + HPA
