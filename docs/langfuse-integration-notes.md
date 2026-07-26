# Langfuse OpenTelemetry Integration Notes

This document provides technical details, design rationale, and execution instructions for the Langfuse OpenTelemetry (OTel) observability integration in `apps/ai`.

---

## 1. Where Real Instrumentation Lives

Instrumentation for LLM interactions does **not** rely on hand-written span wrappers around Bedrock API calls. Instead, instrumentation leverages `livekit-agents`' built-in OpenTelemetry span generation.

The integration is initialized via `apps/ai/observability/langfuse_otel.py::setup_langfuse_tracing()`, which configures an `OTLPSpanExporter` pointed directly at Langfuse's OpenTelemetry endpoint (`/api/public/otel/v1/traces`) with HTTP Basic Authentication (`LANGFUSE_PUBLIC_KEY:LANGFUSE_SECRET_KEY`). This tracer provider is registered with both `opentelemetry.trace` and `livekit.agents.telemetry`.

---

## 2. Architectural Rationale

QuickVoice's application code never invokes AWS Bedrock APIs directly. Instead, `apps/ai/handlers/voice_provider_adapters.py` constructs a `livekit.plugins.aws.LLM` plugin object.

The underlying framework (`livekit-agents`) automatically emits OTLP/OpenTelemetry-compatible spans for every chat completion streaming request. Re-registering the framework's tracer provider to export to Langfuse's OTLP receiver is the idiomatic, production-grade integration point—not a manual wrapper workaround.

---

## 3. Network Boundary Stubbing Rationale (`BEDROCK_STUB=true`)

Testing and validation were conducted using a network-level stub (`BEDROCK_STUB=true`) because AWS Bedrock provides no free tier and charges per token from the first API call.

- **Scope of Stubbing**: Only the low-level AWS network client method (`aiobotocore.session.AioSession.create_client`) is faked inside `scripts/demo_traced_call.py`.
- **Production Isolation**: Production code (`voice_provider_adapters.py`, `main.py`, `setup_langfuse_tracing()`) remains 100% untouched and unaware of the stub.
- **Parity**: The exact same unmodified adapter setup, LiveKit framework code, OpenTelemetry exporter, and Langfuse scoring logic execute identically regardless of whether the call targets the stub or real AWS endpoints.

---

## 4. Model Catalog Selection vs. Fallback

The "Haiku to Nova Micro fallback" noted in configuration manifests represents model catalog metadata. There is currently **no automatic runtime failover or fallback logic** implemented in the codebase.

The demonstration script explicitly supports switching models via the `--model` CLI argument:
- Default: `us.anthropic.claude-haiku-4-5-20251001-v1:0`
- Alternate: `us.amazon.nova-micro-v1:0`

Running with `--model us.amazon.nova-micro-v1:0` verifies that alternate catalog models pass through the exact same adapter and tracing pipeline.

---

## 5. How to Run Against Real AWS Bedrock

To execute against live AWS Bedrock without code changes:

1. Unset `BEDROCK_STUB` (or set `BEDROCK_STUB=false`).
2. Configure real credentials in `apps/ai/.env`:

```env
LANGFUSE_TRACING_ENABLED=true
LANGFUSE_PUBLIC_KEY=pk-lf-your-public-key
LANGFUSE_SECRET_KEY=sk-lf-your-secret-key
LANGFUSE_HOST=https://cloud.langfuse.com

AWS_ACCESS_KEY_ID=your-aws-access-key
AWS_SECRET_ACCESS_KEY=your-aws-secret-key
AWS_REGION=us-east-1
```

3. Run the demo script:

```bash
cd apps/ai
uv run --with-requirements requirements.txt --with langfuse python scripts/demo_traced_call.py
```
