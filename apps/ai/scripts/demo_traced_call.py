import argparse
import asyncio
import os
import sys
import time

import opentelemetry.trace
from langfuse import get_client
from livekit.agents import llm

# Ensure apps/ai directory is in sys.path when script is executed directly
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

# AWS Bedrock runtime network boundary stub (only when BEDROCK_STUB=true)
if os.getenv("BEDROCK_STUB") == "true":
    try:
        import aiobotocore.session

        _original_create_client = aiobotocore.session.AioSession.create_client

        def _stubbed_create_client(self, service_name, *args, **kwargs):
            if service_name == "bedrock-runtime":

                class _FakeBedrockClientContext:
                    async def __aenter__(self):
                        class _FakeBedrockClient:
                            async def converse_stream(self, **kwargs):
                                model_id = kwargs.get("modelId") or kwargs.get("model") or "unknown-model"
                                if "nova-micro" in model_id:
                                    input_tokens, output_tokens = 34, 22
                                else:
                                    input_tokens, output_tokens = 28, 18
                                total_tokens = input_tokens + output_tokens

                                reply_text = (
                                    f"[{model_id}] Your order #12345 from last week has been processed "
                                    "and is currently out for delivery."
                                )

                                async def _fake_stream():
                                    yield {
                                        "contentBlockDelta": {
                                            "delta": {
                                                "text": reply_text
                                            }
                                        }
                                    }
                                    yield {
                                        "metadata": {
                                            "usage": {
                                                "inputTokens": input_tokens,
                                                "outputTokens": output_tokens,
                                                "totalTokens": total_tokens,
                                            }
                                        }
                                    }

                                return {
                                    "ResponseMetadata": {
                                        "RequestId": f"fake-bedrock-{hash(model_id) & 0xffffffff:08x}",
                                        "HTTPStatusCode": 200,
                                    },
                                    "stream": _fake_stream(),
                                }

                        return _FakeBedrockClient()

                    async def __aexit__(self, exc_type, exc_val, exc_tb):
                        pass

                return _FakeBedrockClientContext()

            return _original_create_client(self, service_name, *args, **kwargs)

        aiobotocore.session.AioSession.create_client = _stubbed_create_client
    except ImportError:
        pass

from handlers.config_handler import DEFAULT_CONFIG
from handlers.voice_provider_adapters import build_llm_adapter
from observability.langfuse_otel import setup_langfuse_tracing


async def main() -> None:
    parser = argparse.ArgumentParser(description="Demo traced call script for QuickVoice LLM")
    parser.add_argument(
        "--model",
        default="us.anthropic.claude-haiku-4-5-20251001-v1:0",
        help="Bedrock model ID (default: us.anthropic.claude-haiku-4-5-20251001-v1:0)",
    )
    args = parser.parse_args()

    if not setup_langfuse_tracing():
        print("Langfuse tracing is not configured — check .env", file=sys.stderr)
        sys.exit(1)

    tracer = opentelemetry.trace.get_tracer(__name__)

    try:
        with tracer.start_as_current_span("quickvoice_demo_call") as span:
            span_ctx = span.get_span_context()
            trace_id_hex = format(span_ctx.trace_id, "032x")
            print(f"Trace ID (for Langfuse UI search): {trace_id_hex}")

            llm_config = {"provider": "bedrock", "model": args.model}
            llm_adapter = build_llm_adapter(llm_config)

            chat_ctx = llm.ChatContext()
            chat_ctx.add_message(
                role="system",
                content=DEFAULT_CONFIG["system_prompt"],
            )
            chat_ctx.add_message(
                role="user",
                content="Hi, I'd like to check the status of my order from last week.",
            )

            start_time = time.perf_counter()
            try:
                stream = llm_adapter.chat(chat_ctx=chat_ctx)
                collected = await stream.collect()
                elapsed = time.perf_counter() - start_time
                print(f"\nCall completed in {elapsed:.2f}s")
                print(f"Response text: {collected.text}")
                print(f"Usage: {collected.usage}")

                # Heuristic quality score evaluation
                has_text = bool(collected.text and collected.text.strip())
                is_fast = elapsed <= 6.0

                if has_text and is_fast:
                    score_value = 1
                    score_comment = "Pass: Response text non-empty and latency <= 6.0s."
                else:
                    score_value = 0
                    failures = []
                    if not has_text:
                        failures.append("response text is empty")
                    if not is_fast:
                        failures.append(f"latency {elapsed:.2f}s > 6.0s")
                    score_comment = "Fail: " + ", ".join(failures)

                try:
                    langfuse_client = get_client()
                    langfuse_client.create_score(
                        trace_id=trace_id_hex,
                        name="response-quality-heuristic",
                        value=score_value,
                        comment=score_comment,
                    )
                    print(f"Submitted score '{score_value}' ({score_comment}) for trace_id: {trace_id_hex}")
                except Exception as score_err:
                    print(f"Warning: Failed to create Langfuse score: {score_err}", file=sys.stderr)

            except Exception as err:
                elapsed = time.perf_counter() - start_time
                print(f"\nCall failed after {elapsed:.2f}s: {err}", file=sys.stderr)
                raise
    finally:
        provider = opentelemetry.trace.get_tracer_provider()
        if hasattr(provider, "force_flush"):
            provider.force_flush(timeout_millis=5000)

        try:
            langfuse_client = get_client()
            langfuse_client.flush()
        except Exception as flush_err:
            print(f"Langfuse client flush warning: {flush_err}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
