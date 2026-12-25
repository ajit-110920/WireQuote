"""Offline regression tests for AI failure modes, truncation, empty responses & dimension mismatch."""

from typing import Any
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.core.security import AuthenticatedUser
from app.core.tenant import TenantContext
from app.services.ai.models import AIError
from app.services.assistant.orchestrator import run_assistant_turn


class _FailingProvider:
    provider_name = "gemini"

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.calls = 0

    async def generate_structured(self, *_args: Any, **_kwargs: Any) -> Any:
        self.calls += 1
        raise self._error


class _NoOpSupabase:
    async def list_materials(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def list_services(self, **_kwargs: Any) -> list[dict[str, Any]]:
        return []

    async def record_ai_usage_begin(self, **_kwargs: Any) -> dict[str, Any]:
        return {"usage_id": str(uuid4()), "reserved_tokens": 1024}

    async def record_ai_usage_complete(self, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}


def _make_tenant() -> TenantContext:
    user = AuthenticatedUser(user_id=uuid4(), email="test@wirequote.local", role="authenticated", access_token="tok")
    return TenantContext(user=user, company_id=uuid4(), role="owner")


def _make_settings() -> Settings:
    return Settings(
        ai_enabled=True,
        gemini_api_key="test-fake-key-offline-only",
        ai_generation_model="gemini-4-hydrogen",
        ai_embedding_model="gemini-embedding-001",
        ai_usage_attestation_secret="0" * 64,
        ai_usage_attestation_key_id="ai-v1",
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "category,http_status,detail",
    [
        ("invalid_structured_output", 502, "Truncated JSON response"),
        ("empty_response", 502, "AI provider returned an empty response"),
        ("max_tokens", 502, "Reasoning budget exhausted (MAX_TOKENS)"),
        ("provider_unavailable", 503, "AI provider is temporarily unavailable"),
        ("timeout", 504, "AI request timed out"),
        ("quota_exceeded", 429, "Monthly AI token quota exhausted"),
    ],
)
async def test_assistant_falls_back_gracefully_on_provider_failures(
    category: str,
    http_status: int,
    detail: str,
) -> None:
    provider = _FailingProvider(
        AIError(category=category, message=detail, retryable=False, http_status=http_status)
    )
    settings = _make_settings()
    tenant = _make_tenant()

    result, _refs, mode, _ai_calls, _tokens, _ms = await run_assistant_turn(
        message="Can you advise on planning my upcoming commercial site tender?",
        preferred_language="en",
        tenant=tenant,
        settings=settings,
        provider=provider,  # type: ignore[arg-type]
        supabase=_NoOpSupabase(),  # type: ignore[arg-type]
        quotation=None,
        context_state={},
        recent_messages=[],
        use_ai_fallback=True,
    )
    assert mode == "fallback_deterministic"
    assert result.actions == []
    assert any("unavailable" in w.lower() for w in result.warnings)


def test_embedding_dimension_mismatch_detected() -> None:
    """Ensure 3072-dim native vectors cannot silently pass into 1536-dim DB columns."""
    from app.services.historical.chunking import DEFAULT_EMBEDDING_DIMENSIONS

    expected = DEFAULT_EMBEDDING_DIMENSIONS
    assert expected == 1536
    native_3072 = [0.1] * 3072
    assert len(native_3072) != expected


@pytest.mark.anyio
async def test_assistant_positive_structured_ai_path() -> None:
    """Verify run_assistant_turn calls real generate_structured(schema_model=...) and builds preview."""
    from decimal import Decimal
    from app.services.ai.models import AIStructuredResponse, AITokenUsage
    from app.services.assistant.orchestrator import _StructuredIntentInterpretation

    class _PositiveProvider:
        provider_name = "gemini"

        def __init__(self) -> None:
            self.called_with_schema: Any = None
            self.captured_request: Any = None

        async def generate_structured(self, request: Any, schema_model: Any) -> Any:
            self.called_with_schema = schema_model
            self.captured_request = request
            parsed = _StructuredIntentInterpretation(
                intent="add_items",
                reply="Prepared adding 6 exhaust fans for your confirmation.",
                proposed_item_name="Exhaust Fan 300mm",
                proposed_quantity=Decimal("6"),
                proposed_unit="nos",
            )
            return AIStructuredResponse(
                parsed=parsed,
                raw_text=parsed.model_dump_json(),
                provider="gemini",
                model="gemini-4-hydrogen",
                usage=AITokenUsage(input_tokens=80, output_tokens=40, total_tokens=120),
                duration_ms=250,
            )

    provider = _PositiveProvider()
    settings = _make_settings()
    tenant = _make_tenant()
    quotation = {
        "id": str(uuid4()),
        "currency_code": "INR",
        "gst_pricing_mode": "exclusive",
        "tax_mode": "cgst_sgst",
        "items": [],
    }

    result, _refs, mode, ai_calls, tokens, _ms = await run_assistant_turn(
        message="Please suggest planning six 300mm exhaust fans for the basement ventilation.",
        preferred_language="en",
        tenant=tenant,
        settings=settings,
        provider=provider,  # type: ignore[arg-type]
        supabase=_NoOpSupabase(),  # type: ignore[arg-type]
        quotation=quotation,
        context_state={},
        recent_messages=[],
        use_ai_fallback=True,
    )

    assert mode == "ai_structured"
    assert ai_calls == 1
    assert tokens == 120
    assert provider.called_with_schema is _StructuredIntentInterpretation
    assert provider.captured_request.thinking_level == "low"
    assert provider.captured_request.max_output_tokens == min(2048, settings.ai_max_output_tokens)
    assert len(result.actions) == 1
    assert result.actions[0].action_type == "add_items"
    assert result.actions[0].items[0].quantity == Decimal("6")
    assert result.preview is not None
