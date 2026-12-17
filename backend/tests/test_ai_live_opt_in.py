"""Explicit opt-in live Google Gemini smoke test (never runs in standard offline regression)."""

import asyncio
import os

import pytest
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services.ai import (
    AIEmbeddingRequest,
    AIError,
    AISmokeTestSchema,
    AITextRequest,
    GeminiAIProvider,
)


async def _run_with_transient_retry(coro_factory, *, max_attempts: int = 3):
    for attempt in range(max_attempts):
        try:
            return await coro_factory()
        except AIError as exc:
            if not exc.retryable or attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(1.5 * (attempt + 1))


@pytest.mark.live_ai
@pytest.mark.anyio
async def test_opt_in_live_gemini_model_metadata_check() -> None:
    """Zero-generation-cost metadata lookup checking configured model IDs with backend API key."""
    run_meta = os.environ.get("RUN_LIVE_AI_MODEL_CHECK", "").strip().lower() == "true"
    run_smoke = os.environ.get("RUN_LIVE_AI_SMOKE", "").strip().lower() == "true"
    if not (run_meta or run_smoke):
        pytest.skip(
            "Opt-in Gemini model availability check skipped unless RUN_LIVE_AI_MODEL_CHECK=true."
        )

    get_settings.cache_clear()
    settings: Settings = get_settings()
    if not settings.is_ai_available:
        pytest.skip("Live model check requires AI_ENABLED=true and GEMINI_API_KEY.")

    provider = GeminiAIProvider(settings)
    try:
        capabilities = await provider.verify_models(
            generation_model=settings.ai_generation_model,
            embedding_model=settings.ai_embedding_model,
        )
        assert len(capabilities) == 2
        for cap in capabilities:
            print(
                f"[LIVE_AI_META] role={cap.requested_role} model={cap.model} "
                f"found={cap.found} supported={cap.supports_requested_action} "
                f"in_limit={cap.input_token_limit} out_limit={cap.output_token_limit}"
            )
            assert cap.found is True, f"Model {cap.model} unavailable: {cap.error_message}"
            assert cap.supports_requested_action is True, (
                f"Model {cap.model} lacks required capability for {cap.requested_role}: {cap.supported_actions}"
            )
    finally:
        await GeminiAIProvider.aclose_all()


@pytest.mark.live_ai
@pytest.mark.anyio
async def test_opt_in_live_gemini_provider_smoke() -> None:
    if os.environ.get("RUN_LIVE_AI_SMOKE", "").strip().lower() != "true":
        pytest.skip("Opt-in live AI smoke test skipped unless RUN_LIVE_AI_SMOKE=true.")

    get_settings.cache_clear()
    settings: Settings = get_settings()
    if not settings.is_ai_available:
        pytest.skip("Live AI smoke test requires AI_ENABLED=true and GEMINI_API_KEY.")

    provider = GeminiAIProvider(settings)
    try:
        # 1. Text generation
        text_res = await _run_with_transient_retry(
            lambda: provider.generate_text(
                AITextRequest(
                    prompt="Reply concisely with the exact confirmation token WQ-TEXT-OK.",
                    temperature=0.0,
                    max_output_tokens=512,
                    thinking_level="low",
                )
            )
        )
        assert text_res.text.strip()
        assert text_res.duration_ms >= 0
        assert text_res.usage.input_tokens is not None
        print(
            f"[LIVE_AI_TEXT] model={text_res.model} duration_ms={text_res.duration_ms} "
            f"in_tok={text_res.usage.input_tokens} out_tok={text_res.usage.output_tokens} "
            f"total_tok={text_res.usage.total_tokens}"
        )

        # 2. Structured JSON generation + Pydantic validation
        struct_res = await _run_with_transient_retry(
            lambda: provider.generate_structured(
                AITextRequest(
                    prompt=(
                        "Return connectivity JSON with status='ok', "
                        "domain='electrical_contracting', echo_code='WQ-LIVE', schema_version=1."
                    ),
                    temperature=0.0,
                    max_output_tokens=512,
                    thinking_level="low",
                ),
                AISmokeTestSchema,
            )
        )
        assert isinstance(struct_res.parsed, BaseModel)
        assert struct_res.parsed.status == "ok"
        assert struct_res.parsed.domain == "electrical_contracting"
        assert struct_res.parsed.schema_version == 1
        assert struct_res.duration_ms >= 0
        assert struct_res.usage.input_tokens is not None
        print(
            f"[LIVE_AI_STRUCTURED] model={struct_res.model} duration_ms={struct_res.duration_ms} "
            f"in_tok={struct_res.usage.input_tokens} out_tok={struct_res.usage.output_tokens} "
            f"total_tok={struct_res.usage.total_tokens}"
        )

        # 3. Embedding generation + dimensions
        embed_res = await _run_with_transient_retry(
            lambda: provider.generate_embeddings(
                AIEmbeddingRequest(
                    contents=["100A 4P MCCB copper busbar distribution board"],
                )
            )
        )
        assert len(embed_res.embeddings) == 1
        assert embed_res.dimensions is not None and embed_res.dimensions > 0
        assert len(embed_res.embeddings[0]) == embed_res.dimensions
        assert embed_res.duration_ms >= 0
        print(
            f"[LIVE_AI_EMBED] model={embed_res.model} dimensions={embed_res.dimensions} "
            f"duration_ms={embed_res.duration_ms} in_tok={embed_res.usage.input_tokens} "
            f"total_tok={embed_res.usage.total_tokens}"
        )

        # 4. Error handling for invalid model ID (secret-redacted AIError)
        with pytest.raises(AIError) as exc_info:
            await provider.generate_text(
                AITextRequest(
                    prompt="Ping",
                    model="gemini-nonexistent-wirequote-check-999",
                    max_output_tokens=64,
                )
            )
        assert exc_info.value.category in ("invalid_model", "invalid_request", "unexpected_provider_error")
        assert settings.gemini_api_key not in exc_info.value.message
        print(
            f"[LIVE_AI_ERROR] category={exc_info.value.category} "
            f"http_status={exc_info.value.http_status} retryable={exc_info.value.retryable}"
        )
    finally:
        await GeminiAIProvider.aclose_all()
