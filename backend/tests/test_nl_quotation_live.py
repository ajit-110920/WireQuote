"""Live Supabase integration tests for Milestone 4.4 Natural Language Quotation Builder.

Uses real Supabase Auth, RLS, customers, materials, services, and migration 0022 embeddings
while scripting `AIProvider` so automated live runs incur zero paid Gemini charges.
Never creates persistent drafts automatically or touches personal company data.
"""

from decimal import Decimal
import json
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api.routes.ai import get_ai_provider
from app.main import create_app
from tests.test_ai_live import _load_extra_unassigned_creds
from tests.test_nl_quotation import _FakeNLQuotationAIProvider
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


@pytest.mark.live_supabase
def test_live_nl_quotation_builder_rbac_isolation_confidentiality_and_no_auto_persist() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    if not settings.ai_usage_attestation_secret:
        pytest.skip("AI_USAGE_ATTESTATION_SECRET is required for live NL quotation test.")

    base_url = settings.normalized_supabase_url or ""
    live_settings = settings.model_copy(
        update={
            "ai_enabled": True,
            "gemini_api_key": settings.gemini_api_key or "AIzaSyScriptedLivePlaceholderKey123456",
        }
    )
    fake_provider = _FakeNLQuotationAIProvider()
    app = create_app(settings=live_settings)
    app.dependency_overrides[get_ai_provider] = lambda: fake_provider

    comp_a_id: str | None = None
    user_b_id = ""
    token_a = ""

    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, live_settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http, live_settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )

        comp_a_id = _ensure_company(api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-")
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        headers_b_cross = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        # Snapshot quotation count BEFORE NL proposal generation — must remain unchanged!
        before_quotes = api_client.get("/api/v1/quotations", headers=headers_a, params={"page_size": 5})
        assert before_quotes.status_code == 200
        before_total = before_quotes.json()["total"]

        # Cross-tenant & unassigned user rejection
        assert (
            api_client.post(
                "/api/v1/quotations/nl-generate",
                headers=headers_b_cross,
                json={"prompt_text": "100 mtr 4C 16 sq mm XLPE Armoured Cable", "use_ai": False},
            ).status_code
            == 403
        )
        unassigned = _load_extra_unassigned_creds(env)
        if unassigned:
            tok_c, _ = _supabase_sign_in(http, live_settings, unassigned[0], unassigned[1])
            assert (
                api_client.post(
                    "/api/v1/quotations/nl-generate",
                    headers={"Authorization": f"Bearer {tok_c}", "X-Company-ID": comp_a_id},
                    json={"prompt_text": "100 mtr cable", "use_ai": False},
                ).status_code
                == 403
            )

        try:
            # Viewer role CANNOT invoke NL quotation generation (403)
            assert (
                http.post(
                    f"{base_url}/rest/v1/company_members",
                    headers=_rest_headers(live_settings, token_a),
                    json={"company_id": comp_a_id, "user_id": user_b_id, "role": "viewer"},
                ).status_code
                in (200, 201)
            )
            assert (
                api_client.post(
                    "/api/v1/quotations/nl-generate",
                    headers=headers_b_cross,
                    json={"prompt_text": "50 mtr M43-CBL-4C16", "use_ai": False},
                ).status_code
                == 403
            )

            # Owner runs NL generation with scripted AI provider (zero paid Gemini calls)
            resp = api_client.post(
                "/api/v1/quotations/nl-generate",
                headers=headers_a,
                json={
                    "prompt_text": (
                        "100 metres of 4 Core 16 sq mm XLPE Armoured Cable Polycab\n"
                        "100 metres of Armoured Cable Laying & Termination Labour\n"
                        "40% advance, valid for 30 days"
                    ),
                    "use_ai": True,
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["extraction_mode"] == "ai_structured"
            assert body["commercial_terms"]["validity_days"] == 30
            assert Decimal(body["commercial_terms"]["requested_advance_value"]) == Decimal("40.00")
            raw = json.dumps(body)
            assert "purchase_price" not in raw and "cost_price" not in raw
            assert "299.99" not in raw and "77.77" not in raw

            # Zero persisted drafts or quote numbers consumed by temporary AI proposal!
            after_quotes = api_client.get("/api/v1/quotations", headers=headers_a, params={"page_size": 5})
            assert after_quotes.status_code == 200
            assert after_quotes.json()["total"] == before_total
        finally:
            if comp_a_id and user_b_id and token_a:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(live_settings, token_a),
                )


@pytest.mark.live_supabase
def test_live_quotation_draft_idempotency_0023() -> None:
    """Verify migration 0023 concurrent duplicate prevention, 409 conflict, replay & isolation on live Supabase."""
    from concurrent.futures import ThreadPoolExecutor
    from uuid import uuid4

    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    base_url = settings.normalized_supabase_url or ""

    app = create_app(settings=settings)
    created_ids: list[str] = []
    comp_a_id: str | None = None
    user_b_id = ""
    token_a = ""

    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-")
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}

        cust_res = api_client.get("/api/v1/customers", headers=headers_a, params={"page_size": 1, "status": "active"})
        assert cust_res.status_code == 200
        if cust_res.json()["items"]:
            customer_id = cust_res.json()["items"][0]["id"]
        else:
            ins_cust = api_client.post(
                "/api/v1/customers",
                headers=headers_a,
                json={
                    "customer_type": "business",
                    "name": "WireQuote M44 Idempotency Customer",
                    "state": "Maharashtra",
                },
            )
            assert ins_cust.status_code in (200, 201), ins_cust.text
            customer_id = ins_cust.json()["id"]

        req_id_1 = str(uuid4())
        req_id_2 = str(uuid4())
        base_payload = {
            "customer_id": customer_id,
            "client_request_id": req_id_1,
            "title": "M44 Idempotency Live Verification",
            "quotation_date": "2026-12-23",
            "gst_pricing_mode": "exclusive",
            "tax_mode": "auto",
            "discount_type": "none",
            "discount_value": "0.00",
            "items": [
                {
                    "item_type": "custom",
                    "name": "4C 16 sq mm XLPE Cable",
                    "unit_name": "Mtr",
                    "quantity": "10.000",
                    "unit_price": "450.00",
                    "gst_rate": "18.00",
                    "tax_treatment": "taxable",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "sort_order": 0,
                }
            ],
        }

        def _post_independent(payload: dict[str, Any], token: str) -> tuple[int, dict[str, Any]]:
            with TestClient(create_app(settings=settings)) as c:
                r = c.post(
                    "/api/v1/quotations",
                    headers={"Authorization": f"Bearer {token}", "X-Company-ID": comp_a_id},
                    json=payload,
                )
                return r.status_code, r.json()

        try:
            # 1. Two simultaneous requests with identical client_request_id over independent connections
            with ThreadPoolExecutor(max_workers=2) as pool:
                f1 = pool.submit(_post_independent, base_payload, token_a)
                f2 = pool.submit(_post_independent, base_payload, token_a)
                (s1, b1), (s2, b2) = f1.result(), f2.result()

            assert s1 in (200, 201) and s2 in (200, 201), f"Unexpected statuses: {s1} {b1} / {s2} {b2}"
            assert b1["id"] == b2["id"]
            assert b1["quotation_number"] == b2["quotation_number"]
            assert Decimal(b1["grand_total"]) == Decimal("5310.00")
            created_ids.append(b1["id"])

            # 2. Sequential replay with same ID + same payload returns original quotation
            s_replay, b_replay = _post_independent(base_payload, token_a)
            assert s_replay in (200, 201)
            assert b_replay["id"] == b1["id"]
            assert b_replay["quotation_number"] == b1["quotation_number"]

            # 3. Same ID + different payload returns HTTP 409 Conflict
            tampered = dict(base_payload, title="Tampered Title Same Key")
            s_conflict, _ = _post_independent(tampered, token_a)
            assert s_conflict == 409

            # 4. Different client_request_id with identical content creates a distinct intentional quotation
            distinct_payload = dict(base_payload, client_request_id=req_id_2)
            s_new, b_new = _post_independent(distinct_payload, token_a)
            assert s_new in (200, 201)
            assert b_new["id"] != b1["id"]
            assert b_new["quotation_number"] != b1["quotation_number"]
            created_ids.append(b_new["id"])

            # 5. Cross-user replay inside same company is rejected (403)
            assert (
                http.post(
                    f"{base_url}/rest/v1/company_members",
                    headers=_rest_headers(settings, token_a),
                    json={"company_id": comp_a_id, "user_id": user_b_id, "role": "estimator"},
                ).status_code
                in (200, 201)
            )
            s_cross, _ = _post_independent(base_payload, token_b)
            assert s_cross in (403, 409)
        finally:
            if comp_a_id and user_b_id and token_a:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(settings, token_a),
                )
            for qid in created_ids:
                if comp_a_id:
                    api_client.post(f"/api/v1/quotations/{qid}/archive", headers=headers_a)
