"""Real Supabase integration, RLS, trigger invalidation, confidentiality & RBAC tests for Milestone 4.3.

Uses real Supabase Auth (User A, User B, and unassigned User C), PostgreSQL 16 + pgvector
HNSW RPCs (`upsert_catalogue_item_embeddings`, `search_catalogue_item_embeddings`), and
automatic invalidation triggers from migration 0022 while scripting `AIProvider` so live
automated runs incur zero paid Gemini charges and never touch personal company data.
"""

from decimal import Decimal
import json
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings
from app.main import create_app
from app.services.ai.base import AIProvider
from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIModelCapability,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
)
from tests.test_ai_live import _load_extra_unassigned_creds
from tests.test_catalogue_matching import _domain_vector
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


class _ScriptedMatchingLiveAIProvider(AIProvider):
    """Deterministic scripted AIProvider yielding 1536-dim L2 vectors without external Gemini cost."""

    provider_name = "gemini"

    def __init__(self, settings: Settings, *, fail_mode: str | None = None) -> None:
        self._settings = settings
        self.fail_mode = fail_mode
        self.embed_calls = 0

    async def generate_text(self, request: AITextRequest) -> AITextResponse:  # pragma: no cover
        raise NotImplementedError

    async def generate_structured(
        self, request: AITextRequest, schema_model: type[Any]
    ) -> AIStructuredResponse[Any]:  # pragma: no cover
        raise NotImplementedError

    async def generate_embeddings(self, request: AIEmbeddingRequest) -> AIEmbeddingResponse:
        self.embed_calls += 1
        if self.fail_mode == "quota":
            raise AIError(
                category="quota_exhausted",
                message="Quota limit reached in live fallback check",
                http_status=429,
                retryable=False,
            )
        dims = request.output_dimensionality or 1536
        vecs = [_domain_vector(c, dims=dims) for c in request.contents]
        return AIEmbeddingResponse(
            embeddings=vecs,
            dimensions=dims,
            provider="gemini",
            model=request.model or self._settings.ai_embedding_model,
            duration_ms=4,
            usage=AITokenUsage(
                input_tokens=max(1, len(request.contents) * 6),
                total_tokens=max(1, len(request.contents) * 6),
            ),
        )

    async def verify_models(
        self, *, generation_model: str, embedding_model: str
    ) -> list[AIModelCapability]:
        return [
            AIModelCapability(model_name=generation_model, available=True, supports_generate_content=True),
            AIModelCapability(model_name=embedding_model, available=True, supports_embeddings=True),
        ]

    async def aclose(self) -> None:
        return None


def _ensure_material(
    api_client: TestClient,
    headers: dict[str, str],
    *,
    code: str,
    name: str,
    brand: str,
    model_number: str,
    specifications: str,
    selling_price: str,
    purchase_price: str,
    category_id: str,
    unit_id: str,
) -> dict[str, Any]:
    existing = api_client.get(
        "/api/v1/materials",
        headers=headers,
        params={"search": code, "status": "all", "page_size": 25},
    )
    assert existing.status_code == 200
    for item in existing.json()["items"]:
        if (item.get("material_code") or "").strip().lower() == code.lower():
            if not item.get("is_active", True):
                res_restore = api_client.post(f"/api/v1/materials/{item['id']}/restore", headers=headers)
                assert res_restore.status_code == 200
            upd = api_client.patch(
                f"/api/v1/materials/{item['id']}",
                headers=headers,
                json={
                    "category_id": category_id,
                    "unit_id": unit_id,
                    "name": name,
                    "brand": brand,
                    "model_number": model_number,
                    "specifications": specifications,
                    "selling_price": selling_price,
                    "purchase_price": purchase_price,
                    "gst_rate": "18.00",
                    "hsn_code": "8544",
                },
            )
            assert upd.status_code == 200
            return upd.json()

    created = api_client.post(
        "/api/v1/materials",
        headers=headers,
        json={
            "category_id": category_id,
            "unit_id": unit_id,
            "name": name,
            "material_code": code,
            "brand": brand,
            "model_number": model_number,
            "specifications": specifications,
            "selling_price": selling_price,
            "purchase_price": purchase_price,
            "gst_rate": "18.00",
            "hsn_code": "8544",
        },
    )
    assert created.status_code == 201
    return created.json()


def _ensure_service(
    api_client: TestClient,
    headers: dict[str, str],
    *,
    code: str,
    name: str,
    description: str,
    selling_price: str,
    cost_price: str,
    unit_id: str,
) -> dict[str, Any]:
    existing = api_client.get(
        "/api/v1/services",
        headers=headers,
        params={"search": code, "status": "all", "page_size": 25},
    )
    assert existing.status_code == 200
    for item in existing.json()["items"]:
        if (item.get("service_code") or "").strip().lower() == code.lower():
            if not item.get("is_active", True):
                res_restore = api_client.post(f"/api/v1/services/{item['id']}/restore", headers=headers)
                assert res_restore.status_code == 200
            upd = api_client.patch(
                f"/api/v1/services/{item['id']}",
                headers=headers,
                json={
                    "unit_id": unit_id,
                    "name": name,
                    "description": description,
                    "selling_price": selling_price,
                    "cost_price": cost_price,
                    "gst_rate": "18.00",
                    "sac_code": "9954",
                },
            )
            assert upd.status_code == 200
            return upd.json()

    created = api_client.post(
        "/api/v1/services",
        headers=headers,
        json={
            "unit_id": unit_id,
            "name": name,
            "service_code": code,
            "description": description,
            "selling_price": selling_price,
            "cost_price": cost_price,
            "gst_rate": "18.00",
            "sac_code": "9954",
        },
    )
    assert created.status_code == 201
    return created.json()


@pytest.mark.live_supabase
def test_live_catalogue_matching_rls_invalidation_confidentiality_and_rbac() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    if not settings.ai_usage_attestation_secret:
        pytest.skip("AI_USAGE_ATTESTATION_SECRET is required for live catalogue matching test.")

    base_url = settings.normalized_supabase_url or ""
    assert base_url and settings.supabase_publishable_key

    # Ensure AI paths execute cleanly with scripted zero-cost embeddings
    live_settings = settings.model_copy(
        update={
            "ai_enabled": True,
            "gemini_api_key": settings.gemini_api_key or "AIzaSyScriptedLivePlaceholderKey123456",
        }
    )
    fake_provider = _ScriptedMatchingLiveAIProvider(live_settings)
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

        # Dedicated isolated M43 test companies — NEVER touch user's personal company
        comp_a_id = _ensure_company(api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-")
        comp_b_id = _ensure_company(api_client, token_b, "WireQuote E2E M43 Secondary", "WQ-M43B-")
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        headers_b_cross = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        status_probe = api_client.get("/api/v1/catalogue/match/status", headers=headers_a)
        if status_probe.status_code == 500 and "catalogue_item_embeddings" in status_probe.text:
            pytest.skip("Migration 0022_catalogue_matching.sql not yet applied remotely.")
        assert status_probe.status_code == 200

        # Ensure AI is enabled on isolated M43 Tenant A
        assert (
            api_client.patch(
                "/api/v1/ai/settings",
                headers=headers_a,
                json={
                    "is_ai_enabled": True,
                    "monthly_request_limit": 5000,
                    "monthly_token_limit": 5000000,
                    "max_concurrent_requests": 5,
                },
            ).status_code
            == 200
        )

        # Bootstrap or fetch category & unit for M43 Company A
        api_client.post("/api/v1/materials/bootstrap-defaults", headers=headers_a)
        cats_resp = api_client.get("/api/v1/materials/categories", headers=headers_a)
        assert cats_resp.status_code == 200 and len(cats_resp.json()) >= 1
        cat_row = cats_resp.json()[0]
        units_resp = api_client.get("/api/v1/materials/units", headers=headers_a)
        assert units_resp.status_code == 200 and len(units_resp.json()) >= 1
        unit_row = next(
            (u for u in units_resp.json() if (u.get("symbol") or "").lower() == "mtr"),
            units_resp.json()[0],
        )

        mat_cable = _ensure_material(
            api_client,
            headers_a,
            code="M43-CBL-4C16",
            name="4 Core 16 sq mm XLPE Armoured Cable",
            brand="Polycab",
            model_number="PC-4C16-LIVE",
            specifications="4C x 16 sq mm Copper XLPE Armoured 1.1kV",
            selling_price="450.00",
            purchase_price="299.99",  # Confidentiality sentinel
            category_id=cat_row["id"],
            unit_id=unit_row["id"],
        )
        _ensure_material(
            api_client,
            headers_a,
            code="M43-LED-40W",
            name="40W LED Panel Light Fixture",
            brand="Philips",
            model_number="PH-40PNL",
            specifications="40W 6500K Recessed Luminaire",
            selling_price="1950.00",
            purchase_price="1111.11",  # Confidentiality sentinel
            category_id=cat_row["id"],
            unit_id=unit_row["id"],
        )
        srv_laying = _ensure_service(
            api_client,
            headers_a,
            code="M43-SRV-CBL",
            name="Armoured Cable Laying & Termination Labour",
            description="Trench laying, glanding and crimping work",
            selling_price="125.00",
            cost_price="77.77",  # Confidentiality sentinel
            unit_id=unit_row["id"],
        )

        try:
            # 1. Batch embedding creation & retrieval + direct PostgREST SELECT check
            reidx = api_client.post(
                "/api/v1/catalogue/match/reindex",
                headers=headers_a,
                json={"force_all": True, "batch_limit": 100},
            )
            assert reidx.status_code == 200
            assert reidx.json()["indexed_count"] >= 3

            pg_rows_a = http.get(
                f"{base_url}/rest/v1/catalogue_item_embeddings",
                params={"company_id": f"eq.{comp_a_id}", "select": "item_type,item_id,content_sha256"},
                headers=_rest_headers(live_settings, token_a),
            )
            assert pg_rows_a.status_code == 200 and len(pg_rows_a.json()) >= 3

            # 2. Direct PostgREST write rejections on catalogue_item_embeddings
            assert (
                http.delete(
                    f"{base_url}/rest/v1/catalogue_item_embeddings",
                    params={"company_id": f"eq.{comp_a_id}"},
                    headers=_rest_headers(live_settings, token_a),
                ).status_code
                in (401, 403)
            )
            assert (
                http.post(
                    f"{base_url}/rest/v1/catalogue_item_embeddings",
                    headers=_rest_headers(live_settings, token_a),
                    json={"company_id": comp_a_id, "item_type": "material", "item_id": mat_cable["id"]},
                ).status_code
                in (401, 403)
            )

            # 3. Exact code (0 AI calls), fuzzy typos & semantic pgvector HNSW matching + confidentiality
            calls_before = fake_provider.embed_calls
            exact_resp = api_client.post(
                "/api/v1/catalogue/match",
                headers=headers_a,
                json={"items": [{"raw_text": "M43-CBL-4C16"}], "use_semantic": True},
            )
            assert exact_resp.status_code == 200
            exact_body = exact_resp.json()
            assert exact_body["ai_requests_made"] == 0
            assert fake_provider.embed_calls == calls_before
            assert exact_body["results"][0]["match_status"] == "matched"
            assert exact_body["results"][0]["primary_candidate"]["code"] == "M43-CBL-4C16"

            batch_resp = api_client.post(
                "/api/v1/catalogue/match",
                headers=headers_a,
                json={
                    "items": [
                        {"query_index": 0, "raw_text": "4C 16 mm² Cu Armd XLPE Cabl"},
                        {"query_index": 1, "raw_text": "Recessed ceiling luminaire 40W office fixture"},
                        {"query_index": 2, "raw_text": "1.5 sq mm Polycab Copper Wire"},
                        {"query_index": 3, "raw_text": "Supply & installation of 4C 16 sq mm XLPE armoured cable"},
                    ],
                    "use_semantic": True,
                },
            )
            assert batch_resp.status_code == 200
            b_data = batch_resp.json()
            assert b_data["semantic_search_used"] is True
            raw_json = json.dumps(b_data)
            for secret_sentinel in ("purchase_price", "cost_price", "299.99", "1111.11", "77.77"):
                assert secret_sentinel not in raw_json

            assert b_data["results"][0]["primary_candidate"]["code"] == "M43-CBL-4C16"
            assert b_data["results"][1]["primary_candidate"]["code"] == "M43-LED-40W"
            assert b_data["results"][2]["match_status"] == "unmatched"
            assert any("Cross-section mismatch" in w for w in b_data["results"][2]["warnings"])
            assert b_data["results"][3]["detected_intent"] == "combined"

            # 4. Cross-company isolation & unassigned user C checks
            assert (
                api_client.post(
                    "/api/v1/catalogue/match",
                    headers=headers_b_cross,
                    json={"items": [{"raw_text": "M43-CBL-4C16"}], "use_semantic": False},
                ).status_code
                == 403
            )
            assert (
                http.get(
                    f"{base_url}/rest/v1/catalogue_item_embeddings",
                    params={"company_id": f"eq.{comp_a_id}", "select": "id"},
                    headers=_rest_headers(live_settings, token_b),
                ).json()
                == []
            )

            unassigned = _load_extra_unassigned_creds(env)
            if unassigned:
                tok_c, _ = _supabase_sign_in(http, live_settings, unassigned[0], unassigned[1])
                assert (
                    api_client.get(
                        "/api/v1/catalogue/match/status",
                        headers={"Authorization": f"Bearer {tok_c}", "X-Company-ID": comp_a_id},
                    ).status_code
                    == 403
                )

            # 5. RBAC checks: viewer read-only vs estimator reindex allowed (restored in finally)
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
                    "/api/v1/catalogue/match/reindex",
                    headers=headers_b_cross,
                ).status_code
                == 403
            )
            assert (
                api_client.post(
                    "/api/v1/catalogue/match",
                    headers=headers_b_cross,
                    json={"items": [{"raw_text": "M43-CBL-4C16"}], "use_semantic": False},
                ).status_code
                == 200
            )
            assert (
                http.patch(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(live_settings, token_a),
                    json={"role": "estimator"},
                ).status_code
                in (200, 204)
            )
            assert (
                api_client.post(
                    "/api/v1/catalogue/match/reindex",
                    headers=headers_b_cross,
                    json={"batch_limit": 10},
                ).status_code
                == 200
            )

            # 6. Automatic Invalidation Triggers: edit -> archive -> restore -> category -> unit
            upd_mat = api_client.patch(
                f"/api/v1/materials/{mat_cable['id']}",
                headers=headers_a,
                json={"specifications": "4C x 16 sq mm Copper XLPE Armoured 1.1kV Rev2"},
            )
            assert upd_mat.status_code == 200
            after_edit_embs = http.get(
                f"{base_url}/rest/v1/catalogue_item_embeddings",
                params={"company_id": f"eq.{comp_a_id}", "item_id": f"eq.{mat_cable['id']}", "select": "id"},
                headers=_rest_headers(live_settings, token_a),
            ).json()
            assert after_edit_embs == []

            # Re-embed then test archiving invalidates embedding + hides from matching
            assert (
                api_client.post(
                    "/api/v1/catalogue/match/reindex",
                    headers=headers_a,
                    json={"batch_limit": 100},
                ).status_code
                == 200
            )
            assert api_client.post(f"/api/v1/materials/{mat_cable['id']}/archive", headers=headers_a).status_code == 200
            after_arch_match = api_client.post(
                "/api/v1/catalogue/match",
                headers=headers_a,
                json={"items": [{"raw_text": "M43-CBL-4C16"}], "use_semantic": False},
            ).json()
            assert after_arch_match["results"][0]["match_status"] == "unmatched"
            assert (
                http.get(
                    f"{base_url}/rest/v1/catalogue_item_embeddings",
                    params={"company_id": f"eq.{comp_a_id}", "item_id": f"eq.{mat_cable['id']}", "select": "id"},
                    headers=_rest_headers(live_settings, token_a),
                ).json()
                == []
            )

            # Restore -> reindex -> test category rename & unit symbol update invalidations
            assert api_client.post(f"/api/v1/materials/{mat_cable['id']}/restore", headers=headers_a).status_code == 200
            assert api_client.post("/api/v1/catalogue/match/reindex", headers=headers_a).status_code == 200

            orig_cat_name = str(cat_row["name"])
            temp_cat_name = f"{orig_cat_name} M43"[:80]
            try:
                assert (
                    api_client.patch(
                        f"/api/v1/materials/categories/{cat_row['id']}",
                        headers=headers_a,
                        json={"name": temp_cat_name},
                    ).status_code
                    == 200
                )
                assert (
                    http.get(
                        f"{base_url}/rest/v1/catalogue_item_embeddings",
                        params={"company_id": f"eq.{comp_a_id}", "item_id": f"eq.{mat_cable['id']}", "select": "id"},
                        headers=_rest_headers(live_settings, token_a),
                    ).json()
                    == []
                )
            finally:
                api_client.patch(
                    f"/api/v1/materials/categories/{cat_row['id']}",
                    headers=headers_a,
                    json={"name": orig_cat_name},
                )

            assert api_client.post("/api/v1/catalogue/match/reindex", headers=headers_a).status_code == 200
            orig_unit_sym = str(unit_row["symbol"])
            try:
                assert (
                    api_client.patch(
                        f"/api/v1/materials/units/{unit_row['id']}",
                        headers=headers_a,
                        json={"symbol": "MtrX"},
                    ).status_code
                    == 200
                )
                # Shared unit update must invalidate BOTH material and service embeddings!
                rem_embs = http.get(
                    f"{base_url}/rest/v1/catalogue_item_embeddings",
                    params={
                        "company_id": f"eq.{comp_a_id}",
                        "item_id": f"in.({mat_cable['id']},{srv_laying['id']})",
                        "select": "id",
                    },
                    headers=_rest_headers(live_settings, token_a),
                ).json()
                assert rem_embs == []
            finally:
                api_client.patch(
                    f"/api/v1/materials/units/{unit_row['id']}",
                    headers=headers_a,
                    json={"symbol": orig_unit_sym},
                )

            # 7. Quota-exhausted & AI-disabled graceful deterministic fallback
            fake_provider.fail_mode = "quota"
            quota_fb = api_client.post(
                "/api/v1/catalogue/match",
                headers=headers_a,
                json={"items": [{"raw_text": "4C 16 sq mm XLPE Armoured Cable"}], "use_semantic": True},
            )
            assert quota_fb.status_code == 200
            assert quota_fb.json()["semantic_search_used"] is False
            assert quota_fb.json()["results"][0]["primary_candidate"]["code"] == "M43-CBL-4C16"

            app_disabled = create_app(settings=live_settings.model_copy(update={"ai_enabled": False, "gemini_api_key": None}))
            with TestClient(app_disabled) as disabled_client:
                dis_resp = disabled_client.post(
                    "/api/v1/catalogue/match",
                    headers=headers_a,
                    json={"items": [{"raw_text": "Armoured Cable Laying Labour"}], "use_semantic": True},
                )
                assert dis_resp.status_code == 200
                assert dis_resp.json()["semantic_search_used"] is False
                assert dis_resp.json()["results"][0]["primary_candidate"]["code"] == "M43-SRV-CBL"

            # Keep Secondary Company clean too
            assert comp_b_id != comp_a_id
        finally:
            if comp_a_id and user_b_id and token_a:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(live_settings, token_a),
                )
