"""Live Supabase integration test for Milestone 4.5 Intelligent Rate Suggestions (after migration 0024)."""

from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


@pytest.mark.live_supabase
def test_live_rate_suggestions_rbac_confidentiality_and_feedback() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    base_url = settings.normalized_supabase_url or ""

    app = create_app(settings=settings)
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
        headers_b = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        # Check migration 0024 deployed remotely
        probe = api_client.get("/api/v1/rates/settings", headers=headers_a)
        if probe.status_code == 404 or probe.status_code == 500:
            pytest.skip("Migration 0024 not yet applied to remote Supabase.")

        assert probe.status_code == 200

        # Cross-tenant denied
        assert (
            api_client.post(
                "/api/v1/rates/suggest",
                headers=headers_b,
                json={"items": [{"description": "4C 16 sq mm cable"}]},
            ).status_code
            == 403
        )

        try:
            # Owner can update & read confidential company rate settings
            patch_res = api_client.patch(
                "/api/v1/rates/settings",
                headers=headers_a,
                json={"target_gross_margin_pct": "22.50", "stale_evidence_days": 365},
            )
            assert patch_res.status_code == 200
            assert patch_res.json()["target_gross_margin_pct"] in ("22.50", 22.5, "22.5")

            # Estimator cannot view or update confidential rate settings or internal costs
            http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a),
                json={"company_id": comp_a_id, "user_id": user_b_id, "role": "estimator"},
            )
            assert api_client.get("/api/v1/rates/settings", headers=headers_b).status_code == 403
            assert (
                api_client.patch(
                    "/api/v1/rates/settings",
                    headers=headers_b,
                    json={"target_gross_margin_pct": "30.00", "stale_evidence_days": 365},
                ).status_code
                == 403
            )
            sug_est = api_client.post(
                "/api/v1/rates/suggest",
                headers=headers_b,
                json={
                    "items": [
                        {
                            "query_index": 0,
                            "description": "4 Core 16 sq mm XLPE Armoured Cable",
                            "item_type": "material",
                            "unit": "Mtr",
                            "quantity": "100",
                        }
                    ]
                },
            )
            assert sug_est.status_code == 200
            b_est = sug_est.json()
            assert b_est["results"][0]["profitability"] is None
            assert b_est["ai_requests_made"] == 0
            small_db_q = b_est["db_queries_executed"]

            # 120-item large batch keeps constant batched query count (zero N+1)
            big_res = api_client.post(
                "/api/v1/rates/suggest",
                headers=headers_a,
                json={
                    "items": [
                        {
                            "query_index": i,
                            "description": "4 Core 16 sq mm XLPE Armoured Cable",
                            "item_type": "material",
                            "unit": "Mtr",
                            "quantity": "10",
                        }
                        for i in range(120)
                    ]
                },
            )
            assert big_res.status_code == 200
            b_big = big_res.json()
            assert b_big["total_items"] == 120
            assert b_big["ai_requests_made"] == 0
            assert b_big["db_queries_executed"] <= 5
            print(
                f"[LIVE_RATE_PERF] small_db_q={small_db_q} small_ms={b_est['latency_ms']} "
                f"big120_db_q={b_big['db_queries_executed']} big120_ms={b_big['latency_ms']}"
            )

            # Feedback recording works for estimator/owner & is isolated from evidence
            fb = api_client.post(
                "/api/v1/rates/feedback",
                headers=headers_b,
                json={
                    "item_type": "material",
                    "decision": "dismissed",
                    "suggested_rate": "450.00",
                    "currency_code": "INR",
                    "confidence_category": "low",
                    "evidence_count": 0,
                },
            )
            assert fb.status_code == 201 and fb.json()["status"] == "recorded"

            # Direct PostgREST table write blocked (RLS + zero INSERT grant)
            assert (
                http.post(
                    f"{base_url}/rest/v1/rate_suggestion_feedback",
                    headers=_rest_headers(settings, token_b),
                    json={
                        "company_id": comp_a_id,
                        "item_type": "material",
                        "decision": "accepted",
                        "confidence_category": "high",
                        "decided_by": user_b_id,
                    },
                ).status_code
                in (401, 403)
            )
        finally:
            http.delete(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
            )
