import base64
import logging
import os

import livekit.agents.telemetry
import opentelemetry.trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

logger = logging.getLogger(__name__)


def setup_langfuse_tracing() -> bool:
    """Configures OpenTelemetry tracing to export spans to Langfuse's OTLP endpoint.

    Returns:
        bool: True if tracing was successfully configured, False otherwise.
    """
    tracing_enabled = os.getenv("LANGFUSE_TRACING_ENABLED")
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    host = os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com")

    if tracing_enabled != "true" or not public_key or not secret_key:
        logger.warning(
            "Langfuse tracing is disabled or missing credentials. "
            "LANGFUSE_TRACING_ENABLED must be 'true' and LANGFUSE_PUBLIC_KEY and "
            "LANGFUSE_SECRET_KEY must be provided."
        )
        return False

    auth_str = f"{public_key}:{secret_key}"
    encoded_auth = base64.b64encode(auth_str.encode("utf-8")).decode("utf-8")

    resource = Resource.create({"service.name": "quickvoice-ai"})
    provider = TracerProvider(resource=resource)

    endpoint = f"{host.rstrip('/')}/api/public/otel/v1/traces"
    exporter = OTLPSpanExporter(
        endpoint=endpoint,
        headers={"Authorization": f"Basic {encoded_auth}"},
    )

    processor = BatchSpanProcessor(exporter)
    provider.add_span_processor(processor)

    current_provider = opentelemetry.trace.get_tracer_provider()
    if type(current_provider).__name__ in {"ProxyTracerProvider", "NoOpTracerProvider"}:
        opentelemetry.trace.set_tracer_provider(provider)
        livekit.agents.telemetry.set_tracer_provider(provider)

    return True
