"""
OTel Tracing Configuration for the Auth Service.
Sets up OTLP HTTP export and installs the W3C TraceContext propagator
so traceparent headers are automatically injected on outbound httpx requests
and extracted on inbound FastAPI requests.
"""
from __future__ import annotations
import logging

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentation
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.sdk.resources import Resource, SERVICE_NAME, SERVICE_VERSION
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.baggage.propagation import W3CBaggagePropagator

from app.core.config import Settings

logger = logging.getLogger(__name__)


def configure_tracing(settings: Settings) -> None:
    """
    Initialise OpenTelemetry for the Auth Service.
    Called once at app startup (inside lifespan).

    Why OTLP HTTP (not gRPC)?
      - Simpler firewall rules (port 4318 instead of 4317)
      - Works in environments where gRPC is blocked
      - Same Jaeger/Tempo backend accepts both
    """
    resource = Resource.create({
        SERVICE_NAME: settings.service_name,
        SERVICE_VERSION: "1.0.0",
        "deployment.environment": settings.environment,
    })

    exporter = OTLPSpanExporter(
        endpoint=f"{settings.otel_exporter_otlp_endpoint}/v1/traces",
    )

    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    # W3C TraceContext + Baggage propagators — compatible with Go SDK
    set_global_textmap(CompositePropagator(propagators=[
        TraceContextTextMapPropagator(),
        W3CBaggagePropagator(),
    ]))

    # Auto-instrument httpx so traceparent is injected on every outbound call
    HTTPXClientInstrumentation().instrument()

    logger.info(
        "otel_tracing_configured",
        extra={
            "service": settings.service_name,
            "endpoint": settings.otel_exporter_otlp_endpoint,
        }
    )
