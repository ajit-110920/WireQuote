"""Comprehensive mocked tests for AI Infrastructure (Milestone 4.1)."""

import asyncio
from decimal import Decimal
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import httpx2
import pytest
from pydantic import BaseModel, Field

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.ai import (
    AIEmbeddingRequest,
    AIError,
    AITextRequest,
    AITokenUsage,
    GeminiAIProvider,
    ReliableAIExecutor,
    redact_sensitive_text,
)
from app.services.quotation_attestation import (
    build_ai_usage_begin_canonical_message,
    build_ai_usage_complete_canonical_message,
    build_attempt_canonical_message,
    sign_hmac_sha256_hex,
    verify_hmac_sha256_hex,
)
from app.services.supabase_rest import get_supabase_rest_client

COMPANY_A = UUID("11111111-1111-1111-1111-111111111111")
COMPANY_B = UUID("22222222-2222-2222-2222-222222222222")
USER_OWNER = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_EST = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
USER_VIEWER = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

QUOTATION_SIGNING_SECRET = "quotation-only-signing-secret-32chars-minimum!"
AI_SIGNING_SECRET = "ai-usage-only-signing-secret-32chars-minimum!"


def _make_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "supabase_url": "https://example.supabase.co",
        "supabase_publishable_key": "sb_publishable_test_key",
        "quotation_attestation_key_id": "v1",
        "quotation_attestation_secret": QUOTATION_SIGNING_SECRET,
        "quotation_attestation_ttl_seconds": 300,
        "ai_usage_attestation_key_id": "ai-v1",
        "ai_usage_attestation_secret": AI_SIGNING_SECRET,
        "ai_usage_attestation_ttl_seconds": 300,
        "ai_enabled": True,
        "ai_provider": "gemini",
        "gemini_api_key": "AIzaSyFakeSecretValueNeverLeak1234567890",
        "ai_generation_model": "gemini-4-hydrogen",
        "ai_embedding_model": "gemini-embedding-001",
        "ai_request_timeout_seconds": 10.0,
        "ai_total_timeout_seconds": 30.0,
        "ai_max_retries": 2,
        "ai_max_output_tokens": 1024,
        "ai_max_input_tokens": 4096,
        "ai_max_response_bytes": 8192,
    }
    defaults.update(overrides)
    return Settings(**defaults)


class _QuoteExtractionSchema(BaseModel):
    item_name: str = Field(min_length=2, max_length=60)
    quantity: int = Field(ge=1, le=1000)
    category: str = Field(pattern=r"^(cable|switchgear|labour)$")
    notes: str | None = None


class _FakeGeminiModels:
    def __init__(self) -> None:
        self.generate_calls: int = 0
        self.embed_calls: int = 0
        self.get_calls: int = 0
        self.generate_side_effects: list[Any] = []
        self.embed_side_effects: list[Any] = []
        self.model_info_map: dict[str, Any] = {}

    async def generate_content(self, **_kwargs: Any) -> Any:
        self.generate_calls += 1
        effect = self.generate_side_effects.pop(0)
        if isinstance(effect, BaseException):
            raise effect
        if callable(effect):
            res = effect()
            if asyncio.iscoroutine(res):
                return await res
            return res
        return effect

    async def embed_content(self, **_kwargs: Any) -> Any:
        self.embed_calls += 1
        effect = self.embed_side_effects.pop(0)
        if isinstance(effect, BaseException):
            raise effect
        return effect

    async def get(self, *, model: str, **_kwargs: Any) -> Any:
        self.get_calls += 1
        entry = self.model_info_map.get(model)
        if isinstance(entry, BaseException):
            raise entry
        if entry is None:
            raise _api_error(404, f"Model {model} not found")
        return entry


class _FakeGeminiClient:
    def __init__(self) -> None:
        self.fake_models = _FakeGeminiModels()
        self.closed = False
        self.aio = SimpleNamespace(models=self.fake_models, aclose=self._aclose)

    async def _aclose(self) -> None:
        self.closed = True

    def close(self) -> None:
        self.closed = True


class _FakeSupabaseAIStore:
    def __init__(self) -> None:
        self.memberships: dict[tuple[UUID, UUID], str] = {
            (COMPANY_A, USER_OWNER): "owner",
            (COMPANY_A, USER_EST): "estimator",
            (COMPANY_A, USER_VIEWER): "viewer",
        }
        self.settings_by_company: dict[UUID, dict[str, Any]] = {
            COMPANY_A: {
                "company_id": str(COMPANY_A),
                "is_ai_enabled": True,
                "monthly_request_limit": 20,
                "monthly_token_limit": 100_000,
                "max_concurrent_requests": 3,
                "updated_at": "2026-12-17T00:00:00Z",
            },
            COMPANY_B: {
                "company_id": str(COMPANY_B),
                "is_ai_enabled": True,
                "monthly_request_limit": 10,
                "monthly_token_limit": 50_000,
                "max_concurrent_requests": 1,
                "updated_at": "2026-12-17T00:00:00Z",
            },
        }
        self.logs: list[dict[str, Any]] = []
        self.leases_by_request: dict[str, int] = {}
        self._lock = asyncio.Lock()

    async def get_membership(
        self, *, company_id: UUID, user_id: UUID, access_token: str  # noqa: ARG002
    ) -> dict[str, Any] | None:
        role = self.memberships.get((company_id, user_id))
        if not role:
            return None
        return {"id": str(uuid4()), "company_id": str(company_id), "user_id": str(user_id), "role": role, "is_active": True}

    async def list_user_memberships(self, *, user_id: UUID, access_token: str) -> list[dict[str, Any]]:  # noqa: ARG002
        out = []
        for (cid, uid), role in self.memberships.items():
            if uid == user_id:
                out.append({"id": str(uuid4()), "company_id": str(cid), "user_id": str(uid), "role": role, "is_active": True})
        return out

    async def get_company_ai_usage_summary(self, *, company_id: UUID, access_token: str) -> dict[str, Any]:  # noqa: ARG002
        s = self.settings_by_company[company_id]
        logs = [row for row in self.logs if row["company_id"] == str(company_id)]
        used = sum(1 for row in logs if row["status"] in ("in_progress", "succeeded"))
        succ = sum(1 for row in logs if row["status"] == "succeeded")
        fail = sum(1 for row in logs if row["status"] in ("failed", "blocked", "timed_out", "rate_limited", "cancelled"))
        conc = sum(1 for row in logs if row["status"] == "in_progress")
        res_tok = sum(row["reserved_tokens"] for row in logs if row["status"] == "in_progress")
        in_tok = sum(row["input_tokens"] or 0 for row in logs)
        out_tok = sum(row["output_tokens"] or 0 for row in logs)
        tot_tok = sum((row["total_tokens"] if row["total_tokens"] is not None else (row["input_tokens"] or 0) + (row["output_tokens"] or 0)) for row in logs)
        partial_cnt = sum(1 for row in logs if row.get("usage_is_partial"))
        costs = [Decimal(row["estimated_cost_usd"]) for row in logs if row["estimated_cost_usd"] is not None]
        return {
            "settings": s,
            "summary": {
                "billing_period_start": "2026-12-01",
                "requests_used": used,
                "succeeded_count": succ,
                "failed_count": fail,
                "active_concurrent_requests": conc,
                "reserved_tokens": res_tok,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": tot_tok,
                "partial_usage_count": partial_cnt,
                "estimated_cost_usd": f"{sum(costs):.6f}" if costs else None,
            },
        }

    async def upsert_company_ai_settings_rpc(
        self,
        *,
        company_id: UUID,
        is_ai_enabled: bool,
        monthly_request_limit: int,
        monthly_token_limit: int | None,
        max_concurrent_requests: int,
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any]:
        updated = {
            "company_id": str(company_id),
            "is_ai_enabled": is_ai_enabled,
            "monthly_request_limit": monthly_request_limit,
            "monthly_token_limit": monthly_token_limit,
            "max_concurrent_requests": max_concurrent_requests,
            "updated_at": "2026-12-17T01:00:00Z",
        }
        self.settings_by_company[company_id] = updated
        return updated

    async def list_ai_usage_logs(
        self, *, company_id: UUID, access_token: str, limit: int = 25  # noqa: ARG002
    ) -> list[dict[str, Any]]:
        rows = [row for row in self.logs if row["company_id"] == str(company_id)]
        return list(reversed(rows))[:limit]

    async def record_ai_usage_begin(
        self,
        *,
        company_id: UUID,
        request_id: UUID,
        operation_type: str,
        provider: str,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any]:
        async with self._lock:
            uid = USER_OWNER
            role = self.memberships.get((company_id, uid))
            if not role or role not in ("owner", "admin", "estimator"):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
            msg = build_ai_usage_begin_canonical_message(
                key_id=key_id,
                company_id=company_id,
                user_id=uid,
                request_id=request_id,
                operation_type=operation_type,
                provider=provider,
                model=model,
                reserved_tokens=reserved_tokens,
                lease_seconds=lease_seconds,
                expires_at_epoch=expires_at_epoch,
            )
            # Isolated AI key ONLY; quotation secret must NOT verify this signature
            if not verify_hmac_sha256_hex(AI_SIGNING_SECRET, msg, attestation_hmac):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid AI attestation")
            s = self.settings_by_company[company_id]
            if not s["is_ai_enabled"]:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="AI disabled for company")
            active_conc = sum(1 for r in self.logs if r["company_id"] == str(company_id) and r["status"] == "in_progress")
            if active_conc >= s["max_concurrent_requests"]:
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Concurrent limit reached")
            used = sum(1 for r in self.logs if r["company_id"] == str(company_id) and r["status"] in ("in_progress", "succeeded"))
            if used >= s["monthly_request_limit"]:
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Monthly limit reached")
            committed_tokens = sum(
                r["reserved_tokens"]
                if r["status"] == "in_progress"
                else (r["total_tokens"] if r["total_tokens"] is not None else (r["input_tokens"] or 0) + (r["output_tokens"] or 0))
                for r in self.logs
                if r["company_id"] == str(company_id)
            )
            if s["monthly_token_limit"] is not None and committed_tokens + reserved_tokens > s["monthly_token_limit"]:
                raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Monthly token quota exceeded")
            row = {
                "id": str(uuid4()),
                "company_id": str(company_id),
                "user_id": str(uid),
                "request_id": str(request_id),
                "operation_type": operation_type,
                "provider": provider,
                "model": model,
                "reserved_tokens": reserved_tokens,
                "input_tokens": None,
                "output_tokens": None,
                "total_tokens": None,
                "estimated_cost_usd": None,
                "attempt_count": 1,
                "usage_is_partial": False,
                "status": "in_progress",
                "duration_ms": None,
                "error_category": None,
                "created_at": "2026-12-17T01:00:00Z",
                "completed_at": None,
            }
            self.leases_by_request[str(request_id)] = lease_seconds
            self.logs.append(row)
            return row

    async def record_ai_usage_complete(
        self,
        *,
        company_id: UUID,
        request_id: UUID,
        status_value: str,
        provider: str,
        model: str,
        input_tokens: int | None,
        output_tokens: int | None,
        total_tokens: int | None,
        estimated_cost_usd: Any,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int | None,
        error_category: str | None,
        expires_at_epoch: int,
        key_id: str,
        attestation_hmac: str,
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any]:
        async with self._lock:
            msg = build_ai_usage_complete_canonical_message(
                key_id=key_id,
                company_id=company_id,
                user_id=USER_OWNER,
                request_id=request_id,
                status_value=status_value,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                estimated_cost_usd=estimated_cost_usd,
                attempt_count=attempt_count,
                usage_is_partial=usage_is_partial,
                duration_ms=duration_ms,
                error_category=error_category,
                expires_at_epoch=expires_at_epoch,
            )
            if not verify_hmac_sha256_hex(AI_SIGNING_SECRET, msg, attestation_hmac):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid AI completion attestation")
            for row in self.logs:
                if row["company_id"] == str(company_id) and row["request_id"] == str(request_id):
                    if row["status"] != "in_progress":
                        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate completion")
                    row["status"] = status_value
                    row["reserved_tokens"] = 0
                    row["input_tokens"] = input_tokens
                    row["output_tokens"] = output_tokens
                    row["total_tokens"] = total_tokens
                    row["estimated_cost_usd"] = f"{estimated_cost_usd:.6f}" if estimated_cost_usd is not None else None
                    row["attempt_count"] = attempt_count
                    row["usage_is_partial"] = usage_is_partial
                    row["duration_ms"] = duration_ms
                    row["error_category"] = error_category
                    row["completed_at"] = "2026-12-17T01:00:01Z"
                    return row
            raise AssertionError("Reservation row missing")


def _api_error(code: int, message: str, *, status_str: str = "ERROR", retry_after: str | None = None) -> genai_errors.APIError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    resp = httpx2.Response(code, headers=headers)
    payload = {"error": {"code": code, "message": message, "status": status_str}}
    if 400 <= code < 500:
        return genai_errors.ClientError(code, payload, resp)
    return genai_errors.ServerError(code, payload, resp)


def _tenant_for(user_id: UUID = USER_OWNER, company_id: UUID = COMPANY_A, role: str = "owner") -> Any:
    return SimpleNamespace(
        user=AuthenticatedUser(user_id=user_id, email="user@example.com", role="authenticated", access_token="jwt-token"),
        company_id=company_id,
        role=role,
    )


def test_config_validation_key_isolation_and_secret_redaction() -> None:
    with pytest.raises(ValueError, match="deprecated"):
        _make_settings(ai_generation_model="gemini-2.5-flash")

    with pytest.raises(ValueError, match="deprecated"):
        _make_settings(ai_embedding_model="text-embedding-004")

    with pytest.raises(ValueError, match="AI_TOTAL_TIMEOUT_SECONDS"):
        _make_settings(ai_request_timeout_seconds=30.0, ai_total_timeout_seconds=15.0)

    # AI signing key must not match or verify quotation finalization payloads and vice versa
    ai_msg = build_ai_usage_begin_canonical_message(
        key_id="v1",
        company_id=COMPANY_A,
        user_id=USER_OWNER,
        request_id=uuid4(),
        operation_type="smoke_test",
        provider="gemini",
        model="gemini-4-hydrogen",
        reserved_tokens=200,
        lease_seconds=120,
        expires_at_epoch=2000000000,
    )
    quote_sig_for_ai = sign_hmac_sha256_hex(QUOTATION_SIGNING_SECRET, ai_msg)
    assert verify_hmac_sha256_hex(AI_SIGNING_SECRET, ai_msg, quote_sig_for_ai) is False

    quote_msg = build_attempt_canonical_message(
        key_id="ai-v1",
        company_id=COMPANY_A,
        quotation_id=uuid4(),
        expected_version=1,
        attempt_id=uuid4(),
        pdf_storage_path="a/b/c.pdf",
        docx_storage_path="a/b/c.docx",
        expires_at_epoch=2000000000,
    )
    ai_sig_for_quote = sign_hmac_sha256_hex(AI_SIGNING_SECRET, quote_msg)
    assert verify_hmac_sha256_hex(QUOTATION_SIGNING_SECRET, quote_msg, ai_sig_for_quote) is False

    # Disabled mode keeps non-AI apps working and hides keys from repr/reason
    disabled = _make_settings(ai_enabled=False, gemini_api_key="AIzaSySecretMustNeverShow12345")
    assert disabled.is_ai_available is False
    assert "AIzaSy" not in repr(disabled)
    assert "AI_ENABLED=false" in (disabled.ai_unavailable_reason or "")

    scrubbed = redact_sensitive_text(
        "Failed https://generativelanguage.googleapis.com/v1?key=AIzaSySecretMustNeverShow12345 x-goog-api-key: AIzaSyOtherSecretValue999",
        extra_secrets=("custom-key",),
    )
    assert "AIzaSy" not in scrubbed


@pytest.mark.anyio
async def test_gemini_provider_text_structured_embeddings_verify_models_and_failures() -> None:
    settings = _make_settings()
    provider = GeminiAIProvider(settings)
    fake_client = _FakeGeminiClient()
    provider._get_client = lambda **_kw: fake_client  # type: ignore[method-assign]

    # 1. Zero-cost model metadata verification
    fake_client.fake_models.model_info_map = {
        "gemini-4-hydrogen": SimpleNamespace(
            supported_actions=["generateContent", "countTokens"],
            input_token_limit=1048576,
            output_token_limit=65536,
        ),
        "gemini-embedding-001": SimpleNamespace(
            supported_actions=["embedContent"],
            input_token_limit=2048,
            output_token_limit=None,
        ),
    }
    caps = await provider.verify_models(
        generation_model="gemini-4-hydrogen",
        embedding_model="gemini-embedding-001",
    )
    assert len(caps) == 2
    assert all(c.found and c.supports_requested_action for c in caps)
    assert fake_client.fake_models.generate_calls == 0

    # 2. Text generation
    fake_client.fake_models.generate_side_effects.append(
        SimpleNamespace(
            text="Three-phase panel estimate summary.",
            usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=12, total_token_count=32),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )
    )
    text_res = await provider.generate_text(AITextRequest(prompt="Summarize scope"))
    assert text_res.text == "Three-phase panel estimate summary."
    assert text_res.usage.estimated_cost_usd is None  # Unknown pricing never fabricated

    # 3. Structured generation + schema failure preserving token usage
    fake_client.fake_models.generate_side_effects.append(
        SimpleNamespace(
            text=json.dumps({"item_name": "4C 25sqmm Armoured Cable", "quantity": 50, "category": "cable"}),
            usage_metadata=SimpleNamespace(prompt_token_count=30, candidates_token_count=18, total_token_count=48),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )
    )
    struct_res = await provider.generate_structured(AITextRequest(prompt="Extract item"), _QuoteExtractionSchema)
    assert struct_res.parsed.quantity == 50

    fake_client.fake_models.generate_side_effects.append(
        SimpleNamespace(
            text=json.dumps({"item_name": "X", "quantity": 0, "category": "invalid"}),
            usage_metadata=SimpleNamespace(prompt_token_count=15, candidates_token_count=8, total_token_count=23),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )
    )
    with pytest.raises(AIError) as exc_info:
        await provider.generate_structured(AITextRequest(prompt="Bad schema"), _QuoteExtractionSchema)
    assert exc_info.value.category == "invalid_structured_response"
    assert exc_info.value.usage and exc_info.value.usage.total_tokens == 23

    # 4. Embeddings
    fake_client.fake_models.embed_side_effects.append(
        SimpleNamespace(
            embeddings=[SimpleNamespace(values=[0.1, 0.2, 0.3])],
            usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=None, total_token_count=100),
        )
    )
    emb_res = await provider.generate_embeddings(AIEmbeddingRequest(contents=["MCB 32A"]))
    assert emb_res.dimensions == 3
    assert emb_res.usage.estimated_cost_usd == Decimal("0.000015")


@pytest.mark.anyio
async def test_executor_retries_accumulate_usage_mark_partial_and_enforce_lease_deadline() -> None:
    settings = _make_settings(ai_max_retries=2, ai_request_timeout_seconds=10.0, ai_total_timeout_seconds=30.0)
    fake_client = _FakeGeminiClient()
    provider = GeminiAIProvider(settings)
    provider._get_client = lambda **_kw: fake_client  # type: ignore[method-assign]
    store = _FakeSupabaseAIStore()
    sleep_delays: list[float] = []

    async def _fake_sleep(seconds: float) -> None:
        sleep_delays.append(seconds)

    executor = ReliableAIExecutor(
        settings=settings,
        provider=provider,
        supabase=store,  # type: ignore[arg-type]
        sleep_fn=_fake_sleep,
    )
    tenant = _tenant_for()

    # Attempt 1 fails with retryable AIError carrying known partial usage (10+5=15);
    # Attempt 2 times out with unknown usage (None);
    # Attempt 3 succeeds (20+8=28) -> total_tokens accumulated = 43, attempt_count = 3, usage_is_partial = True!
    fake_client.fake_models.generate_side_effects.extend(
        [
            AIError(
                category="temporary_provider_error",
                message="Truncated transient failure",
                retryable=True,
                http_status=503,
                usage=AITokenUsage(input_tokens=10, output_tokens=5, total_tokens=15, estimated_cost_usd=Decimal("0.000100")),
            ),
            _api_error(429, "Rate limit exceeded", retry_after="0.6"),
            SimpleNamespace(
                text="Recovered text",
                usage_metadata=SimpleNamespace(prompt_token_count=20, candidates_token_count=8, total_token_count=28),
                candidates=[SimpleNamespace(finish_reason="STOP")],
            ),
        ]
    )
    res = await executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Retry accumulation"))
    assert res.text == "Recovered text"
    assert len(sleep_delays) == 2 and sleep_delays[1] >= 0.6
    assert len(store.logs) == 1
    row = store.logs[0]
    assert row["status"] == "succeeded"
    assert row["attempt_count"] == 3
    assert row["total_tokens"] == 43
    assert row["usage_is_partial"] is True
    assert row["estimated_cost_usd"] is None  # Never claims exact billing when an attempt lacked usage
    assert row["reserved_tokens"] == 0
    # DB lease strictly exceeds total timeout budget
    assert store.leases_by_request[row["request_id"]] >= int(settings.ai_total_timeout_seconds) + 30

    # Permanent 401 auth failure with secret in error text: 1 attempt, redacted, 0 retries
    sleep_delays.clear()
    fake_client.fake_models.generate_side_effects.append(
        _api_error(401, f"API key invalid: {settings.gemini_api_key}")
    )
    with pytest.raises(AIError) as auth_err:
        await executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Auth fail"))
    assert auth_err.value.category == "authentication"
    assert settings.gemini_api_key not in auth_err.value.message
    assert store.logs[-1]["attempt_count"] == 1
    assert store.logs[-1]["usage_is_partial"] is True

    # Bounded overall execution deadline: short total deadline stops retries/sleeps cleanly
    tight_settings = _make_settings(ai_request_timeout_seconds=2.0, ai_total_timeout_seconds=5.0, ai_max_retries=3)
    tight_provider = GeminiAIProvider(tight_settings)

    async def _very_slow(**_kw: Any) -> Any:
        await asyncio.sleep(10.0)
        return None

    tight_provider._get_client = lambda **_kw: SimpleNamespace(  # type: ignore[method-assign]
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=_very_slow), aclose=asyncio.sleep)
    )
    tight_exec = ReliableAIExecutor(settings=tight_settings, provider=tight_provider, supabase=store)  # type: ignore[arg-type]
    # Simulate tighter deadline via quick asyncio task check with small request timeout
    tight_exec._settings = tight_settings.model_copy(update={"ai_total_timeout_seconds": 0.4, "ai_request_timeout_seconds": 0.4})
    with pytest.raises(AIError) as dl_err:
        await tight_exec.generate_text(tenant=tenant, request=AITextRequest(prompt="Deadline test", timeout_seconds=1.0))
    assert dl_err.value.category == "timeout"
    assert store.logs[-1]["status"] == "timed_out"
    assert store.logs[-1]["reserved_tokens"] == 0


@pytest.mark.anyio
async def test_executor_concurrent_token_reservation_and_cancellation() -> None:
    store = _FakeSupabaseAIStore()
    # Set tight monthly_token_limit = 500 and max_concurrent = 5 so token reservation is the binding constraint
    store.settings_by_company[COMPANY_A]["monthly_token_limit"] = 500
    store.settings_by_company[COMPANY_A]["max_concurrent_requests"] = 5
    settings = _make_settings(ai_max_output_tokens=200)
    provider = GeminiAIProvider(settings)
    gate = asyncio.Event()

    async def _gated_generate(**_kw: Any) -> Any:
        await gate.wait()
        return SimpleNamespace(
            text="Token reserved OK",
            usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=10, total_token_count=20),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )

    provider._get_client = lambda **_kw: SimpleNamespace(  # type: ignore[method-assign]
        aio=SimpleNamespace(models=SimpleNamespace(generate_content=_gated_generate), aclose=asyncio.sleep)
    )
    executor = ReliableAIExecutor(settings=settings, provider=provider, supabase=store)  # type: ignore[arg-type]
    tenant = _tenant_for()

    # Each request reserves (~2 + 200) = 202 tokens.
    # 2 concurrent requests reserve 404 <= 500 -> both admitted. 3rd needs 606 > 500 -> 429 BEFORE provider call!
    t1 = asyncio.create_task(executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Req1", max_output_tokens=200)))
    t2 = asyncio.create_task(executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Req2", max_output_tokens=200)))
    await asyncio.sleep(0.05)

    with pytest.raises(HTTPException) as quota_exc:
        await executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Req3", max_output_tokens=200))
    assert quota_exc.value.status_code == 429

    # Cancel t2 cleanly -> releases t2 reservation; complete t1 cleanly -> settles at 20 actual tokens
    t2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t2

    gate.set()
    r1 = await t1
    assert r1.text == "Token reserved OK"

    # Now only 20 tokens are consumed; 20 + 202 = 222 <= 500 -> Req4 is admitted cleanly!
    r4 = await executor.generate_text(tenant=tenant, request=AITextRequest(prompt="Req4", max_output_tokens=200))
    assert r4.text == "Token reserved OK"


def test_ai_api_endpoints_rbac_isolation_model_verify_smoke_test_and_non_ai_compatibility() -> None:
    store = _FakeSupabaseAIStore()
    fake_client = _FakeGeminiClient()
    fake_client.fake_models.model_info_map = {
        "gemini-4-hydrogen": SimpleNamespace(supported_actions=["generateContent"], input_token_limit=1048576, output_token_limit=65536),
        "gemini-embedding-001": SimpleNamespace(supported_actions=["embedContent"], input_token_limit=2048, output_token_limit=None),
    }
    fake_client.fake_models.generate_side_effects.append(
        SimpleNamespace(
            text=json.dumps(
                {
                    "status": "ok",
                    "domain": "electrical_contracting",
                    "echo_code": "WQ-PING",
                    "schema_version": 1,
                }
            ),
            usage_metadata=SimpleNamespace(prompt_token_count=25, candidates_token_count=15, total_token_count=40),
            candidates=[SimpleNamespace(finish_reason="STOP")],
        )
    )

    disabled_app = create_app(_make_settings(ai_enabled=False, gemini_api_key=None, ai_usage_attestation_secret=None))
    with TestClient(disabled_app) as client:
        assert client.get("/api/v1/health").status_code == 200

    settings = _make_settings()
    app = create_app(settings)
    current_user_holder = {"user": AuthenticatedUser(user_id=USER_OWNER, email="o@example.com", role="authenticated", access_token="jwt")}

    provider_instance = GeminiAIProvider(settings)
    provider_instance._get_client = lambda **_kw: fake_client  # type: ignore[method-assign]

    app.dependency_overrides[get_current_user] = lambda: current_user_holder["user"]
    app.dependency_overrides[get_supabase_rest_client] = lambda: store
    app.dependency_overrides[get_ai_provider] = lambda: provider_instance

    with TestClient(app) as client:
        app_no_auth = create_app(settings)
        with TestClient(app_no_auth) as anon_client:
            assert anon_client.get("/api/v1/ai/status", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 401
            assert anon_client.get("/api/v1/ai/models/verify", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 401

        status_res = client.get("/api/v1/ai/status", headers={"X-Company-ID": str(COMPANY_A)})
        assert status_res.status_code == 200
        status_json = status_res.json()
        assert status_json["available"] is True
        assert status_json["total_timeout_seconds"] == 30.0
        assert settings.gemini_api_key not in json.dumps(status_json)
        assert AI_SIGNING_SECRET not in json.dumps(status_json)

        # Free metadata model verification works without generation calls
        verify_res = client.get("/api/v1/ai/models/verify", headers={"X-Company-ID": str(COMPANY_A)})
        assert verify_res.status_code == 200
        assert len(verify_res.json()["models"]) == 2
        assert fake_client.fake_models.generate_calls == 0

        # Controlled synthetic smoke test
        smoke_res = client.post("/api/v1/ai/smoke-test", headers={"X-Company-ID": str(COMPANY_A)})
        assert smoke_res.status_code == 200
        assert smoke_res.json()["parsed"]["echo_code"] == "WQ-PING"

        # Usage reflects smoke test with reserved_tokens = 0, attempt_count = 1
        usage_res = client.get("/api/v1/ai/usage", headers={"X-Company-ID": str(COMPANY_A)})
        assert usage_res.status_code == 200
        assert usage_res.json()["summary"]["requests_used"] == 1
        assert usage_res.json()["summary"]["reserved_tokens"] == 0
        assert usage_res.json()["recent_logs"][0]["attempt_count"] == 1

        # Estimator cannot update AI settings, verify models as admin, or trigger smoke test
        current_user_holder["user"] = AuthenticatedUser(user_id=USER_EST, email="e@example.com", role="authenticated", access_token="jwt")
        assert client.patch("/api/v1/ai/settings", headers={"X-Company-ID": str(COMPANY_A)}, json={"monthly_request_limit": 999}).status_code == 403
        assert client.get("/api/v1/ai/models/verify", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403
        assert client.post("/api/v1/ai/smoke-test", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403
        assert client.get("/api/v1/ai/usage", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 200

        # Cross-tenant access rejected
        assert client.get("/api/v1/ai/status", headers={"X-Company-ID": str(COMPANY_B)}).status_code == 403
