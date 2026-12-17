"""Real Supabase integration tests for Milestone 4.1 AI infrastructure, security, and quotas.

Uses real Supabase Auth, RLS, PostgREST, and HMAC-attested RPCs while mocking the
AIProvider layer so concurrency/quota/security verification incurs zero paid Gemini calls.
"""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
import os
import threading
import time
from typing import Any
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx2
import pytest

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings
from app.main import create_app
from app.services.ai import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIModelCapability,
    AIProvider,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
)
from app.services.quotation_attestation import (
    build_ai_usage_begin_canonical_message,
    build_ai_usage_complete_canonical_message,
    sign_hmac_sha256_hex,
)
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


class _ScriptedLiveAIProvider(AIProvider):
    """Deterministic fake AIProvider driving controlled timings, retries, and usage shapes."""

    provider_name = "gemini"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.delay_seconds: float = 0.0
        self.entered_event: threading.Event | None = None
        self.next_side_effects: list[Any] = []
        self.calls: int = 0

    async def generate_text(self, request: AITextRequest) -> AITextResponse:
        return AITextResponse(
            text="OK",
            provider="gemini",
            model=request.model or self._settings.ai_generation_model,
            usage=AITokenUsage(input_tokens=10, output_tokens=2, total_tokens=12),
            duration_ms=5,
            finish_reason="STOP",
        )

    async def generate_structured(
        self,
        request: AITextRequest,
        schema_model: type[Any],
    ) -> AIStructuredResponse[Any]:
        import asyncio

        self.calls += 1
        if self.entered_event is not None:
            self.entered_event.set()
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)

        if self.next_side_effects:
            effect = self.next_side_effects.pop(0)
            if isinstance(effect, Exception):
                raise effect
            usage = effect
        else:
            usage = AITokenUsage(
                input_tokens=12,
                output_tokens=8,
                total_tokens=20,
                estimated_cost_usd=None,
            )

        parsed = schema_model.model_validate(
            {
                "status": "ok",
                "domain": "electrical_contracting",
                "echo_code": "WQ-PING",
                "schema_version": 1,
            }
        )
        return AIStructuredResponse(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            provider="gemini",
            model=request.model or self._settings.ai_generation_model,
            usage=usage,
            duration_ms=12,
            finish_reason="STOP",
        )

    async def generate_embeddings(
        self,
        request: AIEmbeddingRequest,
    ) -> AIEmbeddingResponse:
        return AIEmbeddingResponse(
            embeddings=[[0.1, 0.2, 0.3] for _ in request.contents],
            dimensions=3,
            provider="gemini",
            model=request.model or self._settings.ai_embedding_model,
            usage=AITokenUsage(input_tokens=5, output_tokens=None, total_tokens=5),
            duration_ms=4,
        )

    async def verify_models(
        self,
        *,
        generation_model: str,
        embedding_model: str,
    ) -> list[AIModelCapability]:
        return [
            AIModelCapability(
                requested_role="generation",
                model=generation_model,
                found=True,
                supported_actions=["generateContent"],
                supports_requested_action=True,
                input_token_limit=1048576,
                output_token_limit=65536,
            ),
            AIModelCapability(
                requested_role="embedding",
                model=embedding_model,
                found=True,
                supported_actions=["embedContent"],
                supports_requested_action=True,
                input_token_limit=2048,
                output_token_limit=1,
            ),
        ]

    async def aclose(self) -> None:
        return None


def _load_extra_unassigned_creds(env: dict[str, str]) -> tuple[str, str] | None:
    env_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "frontend",
        ".env.e2e",
    )
    vals = dict(env)
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip()
    email = os.environ.get("E2E_UNASSIGNED_USER_EMAIL") or vals.get("E2E_UNASSIGNED_USER_EMAIL")
    pwd = os.environ.get("E2E_UNASSIGNED_USER_PASSWORD") or vals.get("E2E_UNASSIGNED_USER_PASSWORD")
    if email and pwd:
        return email.strip(), pwd.strip()
    return None


@pytest.mark.live_supabase
def test_live_supabase_ai_settings_security_attestation_quotas_and_rbac() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live Supabase E2E credentials not configured in frontend/.env.e2e.")
    settings, env = ctx
    if not settings.is_ai_available:
        pytest.skip("Milestone 4.1 live DB test requires AI_ENABLED=true and configured secrets in backend/.env.")

    base_url = settings.normalized_supabase_url
    assert base_url and settings.supabase_publishable_key
    assert settings.ai_usage_attestation_secret
    assert settings.quotation_attestation_secret
    assert settings.ai_usage_attestation_secret != settings.quotation_attestation_secret

    fake_provider = _ScriptedLiveAIProvider(settings)
    app = create_app(settings=settings)
    app.dependency_overrides[get_ai_provider] = lambda: fake_provider

    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, user_a_id = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )

        # Confirm migration 0015 is applied cleanly
        probe = http.get(
            f"{base_url}/rest/v1/company_ai_settings",
            params={"select": "company_id", "limit": "1"},
            headers=_rest_headers(settings, token_a),
        )
        if probe.status_code == 404 or "company_ai_settings" in probe.text:
            pytest.skip("Migration 0015_ai_infrastructure.sql not yet applied remotely.")

        comp_m41 = _ensure_company(api_client, token_a, "WireQuote E2E M41 AI Isolation", "M41-")
        _ensure_company(api_client, token_b, "WireQuote E2E Tenant B", "E2TB-")

        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_m41}
        headers_b_cross = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_m41}

        try:
            # Normalize company AI settings before starting assertions
            reset_resp = api_client.patch(
                "/api/v1/ai/settings",
                headers=headers_a,
                json={
                    "is_ai_enabled": True,
                    "monthly_request_limit": 5000,
                    "monthly_token_limit": 5000000,
                    "max_concurrent_requests": 5,
                },
            )
            assert reset_resp.status_code == 200, reset_resp.text

            # 1. Status + Settings + Zero secret leakage
            status_resp = api_client.get("/api/v1/ai/status", headers=headers_a)
            assert status_resp.status_code == 200
            status_json = status_resp.json()
            assert status_json["ai_enabled"] is True
            assert status_json["provider_configured"] is True
            assert status_json["available"] is True
            assert status_json["company_available"] is True
            serialized = json.dumps(status_json)
            assert settings.normalized_gemini_api_key not in serialized
            assert settings.ai_usage_attestation_secret not in serialized

            usage_0 = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
            base_reqs = int(usage_0["summary"]["requests_used"])
            base_tokens = int(usage_0["summary"]["total_tokens"])

            # 2. Full API workflow -> HMAC begin + complete + usage telemetry
            smoke_1 = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert smoke_1.status_code == 200, smoke_1.text
            assert smoke_1.json()["parsed"]["echo_code"] == "WQ-PING"

            usage_1 = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
            assert int(usage_1["summary"]["requests_used"]) == base_reqs + 1
            assert int(usage_1["summary"]["total_tokens"]) == base_tokens + 20
            assert int(usage_1["summary"]["reserved_tokens"]) == 0
            assert usage_1["recent_logs"][0]["attempt_count"] == 1
            assert usage_1["recent_logs"][0]["usage_is_partial"] is False

            # 3. Retry attempt accounting (attempt_count=2 + usage accumulation)
            fake_provider.next_side_effects = [
                AIError(
                    category="rate_limit",
                    message="Simulated transient 429",
                    retryable=True,
                    http_status=429,
                    retry_after_seconds=0.05,
                    usage=AITokenUsage(input_tokens=6, output_tokens=0, total_tokens=6),
                ),
                AITokenUsage(input_tokens=14, output_tokens=10, total_tokens=24),
            ]
            smoke_retry = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert smoke_retry.status_code == 200, smoke_retry.text
            usage_retry = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
            assert usage_retry["recent_logs"][0]["attempt_count"] == 2
            assert usage_retry["recent_logs"][0]["total_tokens"] == 30
            assert usage_retry["recent_logs"][0]["usage_is_partial"] is False

            # 4. Partial / unavailable provider token metadata (never fabricated)
            fake_provider.next_side_effects = [
                AITokenUsage(input_tokens=None, output_tokens=None, total_tokens=None, estimated_cost_usd=None)
            ]
            smoke_partial = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert smoke_partial.status_code == 200, smoke_partial.text
            usage_partial = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
            latest_partial = usage_partial["recent_logs"][0]
            assert latest_partial["usage_is_partial"] is True
            assert latest_partial["total_tokens"] is None
            assert latest_partial["estimated_cost_usd"] is None

            # 5. Atomic token reservation & concurrent overshoot prevention + reservation release
            cur_summary = usage_partial["summary"]
            cur_reqs = int(cur_summary["requests_used"])
            cur_tokens = int(cur_summary["total_tokens"])
            # /smoke-test reserves ~552 tokens (512 max_out + conservative prompt est).
            # Cap remaining headroom at +650 so 1 request fits and 2nd concurrent request MUST 429!
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={
                        "monthly_request_limit": cur_reqs + 20,
                        "monthly_token_limit": cur_tokens + 650,
                        "max_concurrent_requests": 5,
                    },
                ).status_code
                == 200
            )
            fake_provider.delay_seconds = 3.0
            fake_provider.entered_event = threading.Event()
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_1 = pool.submit(lambda: api_client.post("/api/v1/ai/smoke-test", headers=headers_a))
                assert fake_provider.entered_event.wait(timeout=15), "Req 1 never entered provider"
                mid_usage = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
                assert mid_usage["summary"]["active_concurrent_requests"] >= 1
                assert mid_usage["summary"]["reserved_tokens"] >= 512

                fut_2 = pool.submit(lambda: api_client.post("/api/v1/ai/smoke-test", headers=headers_a))
                res_1 = fut_1.result(timeout=20)
                res_2 = fut_2.result(timeout=20)
            fake_provider.delay_seconds = 0.0
            fake_provider.entered_event = None

            assert res_1.status_code == 200, res_1.text
            assert res_2.status_code == 429, f"Expected 429 token quota rejection, got {res_2.status_code}: {res_2.text}"

            after_res = api_client.get("/api/v1/ai/usage", headers=headers_a).json()
            assert after_res["summary"]["active_concurrent_requests"] == 0
            assert after_res["summary"]["reserved_tokens"] == 0
            # Unused reserved tokens were released -> only +20 consumed -> 630 left -> next 552 req succeeds!
            res_3 = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert res_3.status_code == 200, res_3.text

            # 6. Concurrent request limit (max_concurrent_requests = 1)
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={
                        "monthly_request_limit": cur_reqs + 30,
                        "monthly_token_limit": cur_tokens + 50000,
                        "max_concurrent_requests": 1,
                    },
                ).status_code
                == 200
            )
            fake_provider.delay_seconds = 3.0
            fake_provider.entered_event = threading.Event()
            with ThreadPoolExecutor(max_workers=2) as pool:
                cf_1 = pool.submit(lambda: api_client.post("/api/v1/ai/smoke-test", headers=headers_a))
                assert fake_provider.entered_event.wait(timeout=15), "Conc Req 1 never entered provider"
                cf_2 = pool.submit(lambda: api_client.post("/api/v1/ai/smoke-test", headers=headers_a))
                cr_1 = cf_1.result(timeout=20)
                cr_2 = cf_2.result(timeout=20)
            fake_provider.delay_seconds = 0.0
            fake_provider.entered_event = None
            assert cr_1.status_code == 200, cr_1.text
            assert cr_2.status_code == 429, cr_2.text

            # 7. Monthly request quota enforcement
            cur_after_conc = int(
                api_client.get("/api/v1/ai/usage", headers=headers_a).json()["summary"]["requests_used"]
            )
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={
                        "monthly_request_limit": cur_after_conc + 1,
                        "monthly_token_limit": cur_tokens + 50000,
                        "max_concurrent_requests": 5,
                    },
                ).status_code
                == 200
            )
            assert api_client.post("/api/v1/ai/smoke-test", headers=headers_a).status_code == 200
            req_limit_block = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert req_limit_block.status_code == 429

            # Restore generous limits before remaining security/RBAC checks
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={
                        "monthly_request_limit": 5000,
                        "monthly_token_limit": 5000000,
                        "max_concurrent_requests": 5,
                    },
                ).status_code
                == 200
            )

            # 8. Direct PostgREST write rejection & HMAC / Expiry / Key Isolation / Duplicate settlement
            assert (
                http.post(
                    f"{base_url}/rest/v1/company_ai_settings",
                    headers=_rest_headers(settings, token_a),
                    json={"company_id": comp_m41, "monthly_request_limit": 999999},
                ).status_code
                in (401, 403)
            )
            assert (
                http.post(
                    f"{base_url}/rest/v1/ai_usage_logs",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "company_id": comp_m41,
                        "user_id": user_a_id,
                        "request_id": str(uuid4()),
                        "operation_type": "smoke_test",
                        "provider": "gemini",
                        "model": "gemini-4-hydrogen",
                    },
                ).status_code
                in (401, 403)
            )
            assert (
                http.get(
                    f"{base_url}/rest/v1/ai_usage_signing_secrets",
                    headers=_rest_headers(settings, token_a),
                ).status_code
                in (401, 403, 404)
            )

            req_sec = uuid4()
            valid_exp = int(time.time()) + 180
            expired_exp = int(time.time()) - 120
            msg_valid = build_ai_usage_begin_canonical_message(
                key_id=settings.ai_usage_attestation_key_id,
                company_id=UUID(comp_m41),
                user_id=UUID(user_a_id),
                request_id=req_sec,
                operation_type="smoke_test",
                provider="gemini",
                model="gemini-4-hydrogen",
                reserved_tokens=50,
                lease_seconds=60,
                expires_at_epoch=valid_exp,
            )
            msg_expired = build_ai_usage_begin_canonical_message(
                key_id=settings.ai_usage_attestation_key_id,
                company_id=UUID(comp_m41),
                user_id=UUID(user_a_id),
                request_id=req_sec,
                operation_type="smoke_test",
                provider="gemini",
                model="gemini-4-hydrogen",
                reserved_tokens=50,
                lease_seconds=60,
                expires_at_epoch=expired_exp,
            )

            # 8a. Forged HMAC rejected
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/record_ai_usage_begin",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_m41,
                        "p_request_id": str(req_sec),
                        "p_operation_type": "smoke_test",
                        "p_provider": "gemini",
                        "p_model": "gemini-4-hydrogen",
                        "p_reserved_tokens": 50,
                        "p_lease_seconds": 60,
                        "p_expires_at_epoch": valid_exp,
                        "p_key_id": settings.ai_usage_attestation_key_id,
                        "p_attestation_hmac": "0" * 64,
                    },
                ).status_code
                in (401, 403)
            )
            # 8b. Expired HMAC attestation rejected even if signed validly
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/record_ai_usage_begin",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_m41,
                        "p_request_id": str(req_sec),
                        "p_operation_type": "smoke_test",
                        "p_provider": "gemini",
                        "p_model": "gemini-4-hydrogen",
                        "p_reserved_tokens": 50,
                        "p_lease_seconds": 60,
                        "p_expires_at_epoch": expired_exp,
                        "p_key_id": settings.ai_usage_attestation_key_id,
                        "p_attestation_hmac": sign_hmac_sha256_hex(
                            settings.ai_usage_attestation_secret, msg_expired
                        ),
                    },
                ).status_code
                in (401, 403)
            )
            # 8c. Lease below minimum (60s) rejected
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/record_ai_usage_begin",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_m41,
                        "p_request_id": str(req_sec),
                        "p_operation_type": "smoke_test",
                        "p_provider": "gemini",
                        "p_model": "gemini-4-hydrogen",
                        "p_reserved_tokens": 50,
                        "p_lease_seconds": 10,
                        "p_expires_at_epoch": valid_exp,
                        "p_key_id": settings.ai_usage_attestation_key_id,
                        "p_attestation_hmac": "0" * 64,
                    },
                ).status_code
                == 400
            )
            # 8d. Signing key purpose isolation: QUOTATION key CANNOT authorize AI RPC
            assert (
                http.post(
                    f"{base_url}/rest/v1/rpc/record_ai_usage_begin",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_m41,
                        "p_request_id": str(req_sec),
                        "p_operation_type": "smoke_test",
                        "p_provider": "gemini",
                        "p_model": "gemini-4-hydrogen",
                        "p_reserved_tokens": 50,
                        "p_lease_seconds": 60,
                        "p_expires_at_epoch": valid_exp,
                        "p_key_id": settings.ai_usage_attestation_key_id,
                        "p_attestation_hmac": sign_hmac_sha256_hex(
                            settings.quotation_attestation_secret, msg_valid
                        ),
                    },
                ).status_code
                in (401, 403)
            )
            # 8e. Valid begin -> valid complete -> duplicate settlement rejected (40001 -> 409)
            begin_ok = http.post(
                f"{base_url}/rest/v1/rpc/record_ai_usage_begin",
                headers=_rest_headers(settings, token_a),
                json={
                    "p_company_id": comp_m41,
                    "p_request_id": str(req_sec),
                    "p_operation_type": "smoke_test",
                    "p_provider": "gemini",
                    "p_model": "gemini-4-hydrogen",
                    "p_reserved_tokens": 50,
                    "p_lease_seconds": 60,
                    "p_expires_at_epoch": valid_exp,
                    "p_key_id": settings.ai_usage_attestation_key_id,
                    "p_attestation_hmac": sign_hmac_sha256_hex(
                        settings.ai_usage_attestation_secret, msg_valid
                    ),
                },
            )
            assert begin_ok.status_code == 200, begin_ok.text
            assert begin_ok.json()["lease_expires_at"]

            msg_comp = build_ai_usage_complete_canonical_message(
                key_id=settings.ai_usage_attestation_key_id,
                company_id=UUID(comp_m41),
                user_id=UUID(user_a_id),
                request_id=req_sec,
                status_value="succeeded",
                provider="gemini",
                model="gemini-4-hydrogen",
                input_tokens=10,
                output_tokens=5,
                total_tokens=15,
                estimated_cost_usd=Decimal("0.000010"),
                attempt_count=1,
                usage_is_partial=False,
                duration_ms=25,
                error_category=None,
                expires_at_epoch=valid_exp,
            )
            comp_payload = {
                "p_company_id": comp_m41,
                "p_request_id": str(req_sec),
                "p_status": "succeeded",
                "p_provider": "gemini",
                "p_model": "gemini-4-hydrogen",
                "p_input_tokens": 10,
                "p_output_tokens": 5,
                "p_total_tokens": 15,
                "p_estimated_cost_usd": 0.000010,
                "p_attempt_count": 1,
                "p_usage_is_partial": False,
                "p_duration_ms": 25,
                "p_error_category": None,
                "p_expires_at_epoch": valid_exp,
                "p_key_id": settings.ai_usage_attestation_key_id,
                "p_attestation_hmac": sign_hmac_sha256_hex(
                    settings.ai_usage_attestation_secret, msg_comp
                ),
            }
            comp_ok = http.post(
                f"{base_url}/rest/v1/rpc/record_ai_usage_complete",
                headers=_rest_headers(settings, token_a),
                json=comp_payload,
            )
            assert comp_ok.status_code == 200, comp_ok.text
            dup_comp = http.post(
                f"{base_url}/rest/v1/rpc/record_ai_usage_complete",
                headers=_rest_headers(settings, token_a),
                json=comp_payload,
            )
            assert dup_comp.status_code in (400, 409, 500)
            assert dup_comp.json().get("code") == "40001"

            # 9. Disabled company AI + server AI disabled behavior preserves core non-AI endpoints
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={"is_ai_enabled": False},
                ).status_code
                == 200
            )
            dis_status = api_client.get("/api/v1/ai/status", headers=headers_a).json()
            assert dis_status["company_available"] is False
            dis_smoke = api_client.post("/api/v1/ai/smoke-test", headers=headers_a)
            assert dis_smoke.status_code in (403, 503)
            assert api_client.get("/api/v1/health").status_code == 200
            assert api_client.get("/api/v1/quotations", headers=headers_a).status_code == 200
            assert (
                api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_a,
                    json={"is_ai_enabled": True},
                ).status_code
                == 200
            )

            # Server-level AI disabled verification
            server_disabled_settings = settings.model_copy(update={"ai_enabled": False})
            with TestClient(create_app(settings=server_disabled_settings)) as dis_client:
                srv_st = dis_client.get("/api/v1/ai/status", headers=headers_a)
                assert srv_st.status_code == 200
                assert srv_st.json()["available"] is False
                assert dis_client.post("/api/v1/ai/smoke-test", headers=headers_a).status_code == 503
                assert dis_client.get("/api/v1/health").status_code == 200

            # 10. Cross-tenant, Anonymous & Unassigned-User Isolation
            assert api_client.get("/api/v1/ai/status", headers={"X-Company-ID": comp_m41}).status_code == 401
            assert http.get(f"{base_url}/rest/v1/company_ai_settings", headers=_rest_headers(settings, None)).status_code in (401, 403)
            assert api_client.get("/api/v1/ai/status", headers=headers_b_cross).status_code == 403
            assert api_client.get("/api/v1/ai/usage", headers=headers_b_cross).status_code == 403
            assert http.get(
                f"{base_url}/rest/v1/company_ai_settings",
                params={"company_id": f"eq.{comp_m41}"},
                headers=_rest_headers(settings, token_b),
            ).json() == []
            assert http.get(
                f"{base_url}/rest/v1/ai_usage_logs",
                params={"company_id": f"eq.{comp_m41}"},
                headers=_rest_headers(settings, token_b),
            ).json() == []
            assert http.post(
                f"{base_url}/rest/v1/rpc/get_company_ai_usage_summary",
                headers=_rest_headers(settings, token_b),
                json={"p_company_id": comp_m41},
            ).status_code in (401, 403)

            user_c_creds = _load_extra_unassigned_creds(env)
            if user_c_creds is not None:
                token_c, _ = _supabase_sign_in(http, settings, user_c_creds[0], user_c_creds[1])
                assert api_client.get(
                    "/api/v1/ai/status",
                    headers={"Authorization": f"Bearer {token_c}", "X-Company-ID": comp_m41},
                ).status_code == 403

            # 11. RBAC: admin (allowed), estimator (read-only on usage/status, 403 on admin endpoints), viewer (403 on admin endpoints)
            add_admin = http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a, prefer="return=representation"),
                json={"company_id": comp_m41, "user_id": user_b_id, "role": "admin"},
            )
            assert add_admin.status_code in (200, 201), add_admin.text
            assert api_client.patch(
                "/api/v1/ai/settings",
                headers=headers_b_cross,
                json={"monthly_request_limit": 4500},
            ).status_code == 200
            assert api_client.post("/api/v1/ai/smoke-test", headers=headers_b_cross).status_code == 200

            for ro_role in ("estimator", "viewer"):
                assert http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_m41}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(settings, token_a),
                    json={"role": ro_role},
                ).status_code in (200, 204)
                assert api_client.get("/api/v1/ai/status", headers=headers_b_cross).status_code == 200
                assert api_client.get("/api/v1/ai/usage", headers=headers_b_cross).status_code == 200
                assert api_client.patch(
                    "/api/v1/ai/settings",
                    headers=headers_b_cross,
                    json={"monthly_request_limit": 123},
                ).status_code == 403
                assert api_client.post("/api/v1/ai/smoke-test", headers=headers_b_cross).status_code == 403
                assert api_client.get("/api/v1/ai/models/verify", headers=headers_b_cross).status_code == 403
                assert http.post(
                    f"{base_url}/rest/v1/rpc/upsert_company_ai_settings",
                    headers=_rest_headers(settings, token_b),
                    json={
                        "p_company_id": comp_m41,
                        "p_is_ai_enabled": False,
                        "p_monthly_request_limit": 10,
                        "p_monthly_token_limit": 1000,
                        "p_max_concurrent_requests": 1,
                    },
                ).status_code in (401, 403)
        finally:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{comp_m41}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
            api_client.patch(
                "/api/v1/ai/settings",
                headers=headers_a,
                json={
                    "is_ai_enabled": True,
                    "monthly_request_limit": 5000,
                    "monthly_token_limit": 5000000,
                    "max_concurrent_requests": 5,
                },
            )
