"""Real Supabase integration, worker, pgvector hybrid search, Storage & RBAC tests for Milestone 4.2.

Uses real Supabase Auth (User A, User B, User C, and dedicated zero-membership Worker),
private Storage bucket ('historical-documents'), PostgREST RLS, migrations 0016-0019 RPCs,
real pgvector HNSW search, and background worker loop execution while scripting the AIProvider
layer so repeated live test runs incur zero paid Gemini charges.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import time
from typing import Any
from uuid import UUID, uuid4

import anyio
from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx2
import pytest

from app.api.routes.historical import get_ai_provider
from app.core.config import Settings
from app.main import create_app
from app.services.ai import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIModelCapability,
    AIProvider,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
)
from app.services.historical.chunking import l2_normalize_vector
from app.services.historical.pipeline import (
    WorkerAuthSession,
    claim_next_job,
    process_claimed_job,
)
from app.services.quotation_attestation import (
    build_ai_usage_begin_canonical_message,
    build_ai_usage_complete_canonical_message,
    build_worker_ai_begin_canonical_message,
    build_worker_ai_complete_canonical_message,
    build_worker_claim_canonical_message,
    build_worker_heartbeat_canonical_message,
    sign_hmac_sha256_hex,
    validate_ai_signing_secret,
    validate_worker_signing_secret,
)
from app.services.supabase_rest import SupabaseRestClient
from tests.test_ai_live import _load_extra_unassigned_creds
from tests.test_historical_intelligence import (
    _build_docx_bytes,
    _build_encrypted_pdf_bytes,
    _build_pdf_table_bytes,
    _build_zip_bomb_docx_bytes,
    _deterministic_test_vector,
)
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


class _ScriptedHistoricalLiveAIProvider(AIProvider):
    """Deterministic scripted AIProvider yielding valid 1536-dim vectors & structured items."""

    provider_name = "gemini"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def generate_text(self, request: AITextRequest) -> AITextResponse:
        return AITextResponse(
            text="OK",
            provider="gemini",
            model=request.model or self._settings.ai_generation_model,
            usage=AITokenUsage(input_tokens=10, output_tokens=2, total_tokens=12),
            duration_ms=4,
            finish_reason="STOP",
        )

    async def generate_structured(
        self,
        request: AITextRequest,
        schema_model: type[Any],
    ) -> AIStructuredResponse[Any]:
        parsed = schema_model.model_validate(
            {
                "quotation_reference_raw": "WQ-M42-LIVE",
                "quotation_date_raw": "15-06-2026",
                "currency_raw": "INR",
                "project_description": "Live synthetic electrical panel & cable quotation",
                "quoted_total_raw": "45000.00",
                "tax_info_raw": "GST 18%",
                "discounts_raw": None,
                "requested_advance_raw": "40%",
                "payment_terms": "40% advance, 60% against delivery",
                "commercial_terms": ["Delivery 2 weeks"],
                "items": [
                    {
                        "item_category": "material",
                        "description": "4 Core 16 sq mm Copper Armoured Cable XLPE",
                        "brand": "Polycab",
                        "model_number": "PC-4C16",
                        "technical_specs": "1.1kV XLPE Armoured",
                        "quantity_raw": "100",
                        "unit_raw": "Mtr",
                        "unit_rate_raw": "450.00",
                        "line_amount_raw": "45000.00",
                        "tax_rate_raw": "18%",
                        "source_locator": "Page 1, Table 1, Row 1",
                    }
                ],
                "warnings": [],
            }
        )
        return AIStructuredResponse(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            provider="gemini",
            model=request.model or self._settings.ai_generation_model,
            usage=AITokenUsage(input_tokens=120, output_tokens=80, total_tokens=200),
            duration_ms=10,
            finish_reason="STOP",
        )

    async def generate_embeddings(
        self,
        request: AIEmbeddingRequest,
    ) -> AIEmbeddingResponse:
        vecs = [
            l2_normalize_vector(_deterministic_test_vector(c, dims=request.output_dimensionality or 1536))
            for c in request.contents
        ]
        dims = len(vecs[0]) if vecs else (request.output_dimensionality or 1536)
        return AIEmbeddingResponse(
            embeddings=vecs,
            dimensions=dims,
            provider="gemini",
            model=request.model or self._settings.ai_embedding_model,
            usage=AITokenUsage(input_tokens=25 * max(1, len(vecs)), output_tokens=None, total_tokens=25 * max(1, len(vecs))),
            duration_ms=6,
        )

    async def verify_models(self, *, generation_model: str, embedding_model: str) -> list[AIModelCapability]:
        return []

    async def aclose(self) -> None:
        return None


def _cleanup_company_historical_docs(api_client: TestClient, headers: dict[str, str]) -> None:
    """Cancel any active jobs and permanently delete all historical documents in the isolated company."""
    for status_param in ("active", "archived"):
        resp = api_client.get(
            "/api/v1/historical-documents",
            headers=headers,
            params={"status": status_param, "page_size": 100},
        )
        if resp.status_code != 200:
            continue
        for doc in resp.json().get("items") or []:
            did = doc["id"]
            api_client.post(f"/api/v1/historical-documents/{did}/cancel", headers=headers)
            api_client.delete(f"/api/v1/historical-documents/{did}?confirm=true", headers=headers)


async def _run_worker_once_for_doc(
    *,
    settings: Settings,
    provider: AIProvider,
    worker_token: str,
    worker_uid: UUID,
    worker_id: str,
    target_doc_id: UUID,
    supabase: SupabaseRestClient,
) -> bool:
    """Claim and process queued jobs until target_doc_id is processed (bounded attempts)."""
    for _ in range(10):
        claimed = await claim_next_job(
            supabase=supabase,
            settings=settings,
            worker_token=worker_token,
            worker_user_id=worker_uid,
            worker_id=worker_id,
        )
        if claimed is None:
            return False
        await process_claimed_job(
            claimed=claimed,
            supabase=supabase,
            settings=settings,
            provider=provider,
            worker_token=worker_token,
            worker_user_id=worker_uid,
            worker_id=worker_id,
        )
        if str(claimed["document"]["id"]) == str(target_doc_id):
            return True
    return False


@pytest.mark.live_supabase
def test_live_supabase_historical_pipeline_worker_storage_search_and_security() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live Supabase E2E credentials not configured in frontend/.env.e2e.")
    settings, env = ctx
    if not (settings.is_historical_worker_configured and settings.ai_usage_attestation_secret):
        pytest.skip("Milestone 4.2 live verification requires configured WORKER_SUPABASE_* and signing secrets.")

    base_url = settings.normalized_supabase_url
    assert base_url and settings.supabase_publishable_key
    assert settings.normalized_historical_worker_secret != (settings.ai_usage_attestation_secret or "").strip()
    assert settings.normalized_historical_worker_secret != (settings.quotation_attestation_secret or "").strip()

    fake_provider = _ScriptedHistoricalLiveAIProvider(settings)
    app = create_app(settings=settings)
    app.dependency_overrides[get_ai_provider] = lambda: fake_provider

    comp_a_id: str | None = None
    comp_b_id: str | None = None
    headers_a: dict[str, str] = {}
    headers_b: dict[str, str] = {}
    token_a = ""
    token_b = ""
    user_b_id = ""

    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _user_a_id = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, user_b_id = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )

        # Isolated dedicated companies — NEVER touch personal or M41 AI Isolation data
        comp_a_id = _ensure_company(api_client, token_a, "WireQuote E2E M42 Historical Isolation", "WQ-M42-")
        comp_b_id = _ensure_company(api_client, token_b, "WireQuote E2E M42 Secondary", "WQ-M42B-")
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        headers_b = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_b_id}
        headers_b_cross = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        # Ensure clean baseline in both isolated M42 companies & healthy AI limits on M42 Tenant A
        _cleanup_company_historical_docs(api_client, headers_a)
        _cleanup_company_historical_docs(api_client, headers_b)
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

        try:
            # 1. Authenticate dedicated zero-membership worker & confirm zero memberships + PostgREST isolation
            worker_session = WorkerAuthSession(settings)
            worker_token, worker_uid = anyio.run(worker_session.ensure_token)
            mem_probe = http.get(
                f"{base_url}/rest/v1/company_members",
                params={"select": "id", "user_id": f"eq.{worker_uid}"},
                headers=_rest_headers(settings, worker_token),
            )
            assert mem_probe.status_code == 200 and mem_probe.json() == []

            # 2. Single + Bulk Upload, File Security Validation & Per-Tenant SHA-256 Duplicate Protection
            pdf_valid = _build_pdf_table_bytes(
                header_lines=["Quotation No: WQ-M42-001", "Date: 15-06-2026", "To: Confidential Test Client"],
                table_rows=[
                    ["No", "Particulars", "Qty", "Unit", "Rate", "Amount"],
                    ["1", "4 Core 16 sq mm Copper Armoured Cable XLPE", "100", "Mtr", "450.00", "45000.00"],
                ],
            )
            docx_valid = _build_docx_bytes(
                paragraphs=["Quotation Ref: WQ-M42-DOCX", "Date: 16-06-2026", "HT Panel Erection Works"],
                table_rows=[
                    ["No", "Description", "Qty", "Unit", "Rate", "Amount"],
                    ["1", "11kV VCB HT Panel Installation & Testing", "1", "Job", "25000.00", "25000.00"],
                ],
            )
            enc_pdf = _build_encrypted_pdf_bytes()
            zip_bomb = _build_zip_bomb_docx_bytes()

            bulk_resp = api_client.post(
                "/api/v1/historical-documents/bulk",
                headers=headers_a,
                files=[
                    ("files", ("cable-quote.pdf", pdf_valid, "application/pdf")),
                    ("files", ("cable-quote-dup.pdf", pdf_valid, "application/pdf")),
                    ("files", ("panel-service.docx", docx_valid, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                    ("files", ("encrypted.pdf", enc_pdf, "application/pdf")),
                    ("files", ("bomb.docx", zip_bomb, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
                    ("files", ("corrupt.pdf", b"NOT_A_PDF", "application/pdf")),
                ],
                data={"external_ai_authorized": "true"},
            )
            assert bulk_resp.status_code == 200, bulk_resp.text
            bdata = bulk_resp.json()
            assert bdata["uploaded_count"] == 2
            assert bdata["duplicate_count"] == 1
            assert bdata["rejected_count"] == 3
            pdf_doc = bdata["results"][0]["document"]
            pdf_doc_id = UUID(pdf_doc["id"])
            docx_doc_id = UUID(bdata["results"][2]["document"]["id"])

            # Cross-tenant identical SHA-256 upload succeeds cleanly in Tenant B without disclosing Tenant A
            b_up = api_client.post(
                "/api/v1/historical-documents",
                headers=headers_b,
                files={"file": ("same-in-b.pdf", pdf_valid, "application/pdf")},
            )
            assert b_up.status_code == 201, b_up.text
            b_doc_id = UUID(b_up.json()["document"]["id"])
            assert api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}", headers=headers_b).status_code == 404

            # Cancel b_doc_id immediately so worker claims Tenant A's queued docs first cleanly
            assert api_client.post(f"/api/v1/historical-documents/{b_doc_id}/cancel", headers=headers_b).status_code == 200

            # 3. Direct Storage access checks BEFORE claim (Worker unleased = denied; User B = denied)
            obj_path_a = f"{comp_a_id}/historical/{pdf_doc_id}/original.pdf"
            unleased_dl = http.get(
                f"{base_url}/storage/v1/object/authenticated/{settings.historical_storage_bucket}/{obj_path_a}",
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {worker_token}"},
            )
            assert unleased_dl.status_code in (400, 403, 404)
            cross_dl = http.get(
                f"{base_url}/storage/v1/object/authenticated/{settings.historical_storage_bucket}/{obj_path_a}",
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {token_b}"},
            )
            assert cross_dl.status_code in (400, 403, 404)

            # Worker has zero PostgREST read access to Tenant A tables
            assert http.get(
                f"{base_url}/rest/v1/historical_documents",
                params={"company_id": f"eq.{comp_a_id}"},
                headers=_rest_headers(settings, worker_token),
            ).json() == []

            # 4. Run real worker end-to-end against Supabase for BOTH pdf_doc_id and docx_doc_id
            async def _process_both() -> None:
                sb = SupabaseRestClient(settings)
                try:
                    ok_pdf = await _run_worker_once_for_doc(
                        settings=settings,
                        provider=fake_provider,
                        worker_token=worker_token,
                        worker_uid=worker_uid,
                        worker_id="live-worker-e2e",
                        target_doc_id=pdf_doc_id,
                        supabase=sb,
                    )
                    assert ok_pdf
                    ok_docx = await _run_worker_once_for_doc(
                        settings=settings,
                        provider=fake_provider,
                        worker_token=worker_token,
                        worker_uid=worker_uid,
                        worker_id="live-worker-e2e",
                        target_doc_id=docx_doc_id,
                        supabase=sb,
                    )
                    assert ok_docx
                finally:
                    await SupabaseRestClient.aclose_all()

            anyio.run(_process_both)

            # Worker Storage lease access MUST be revoked immediately after completion
            post_list = http.post(
                f"{base_url}/storage/v1/object/list/{settings.historical_storage_bucket}",
                headers=_rest_headers(settings, worker_token),
                json={"prefix": f"{comp_a_id}/historical/{pdf_doc_id}"},
            )
            assert post_list.status_code == 200 and post_list.json() == []
            post_dl = http.get(
                f"{base_url}/storage/v1/object/authenticated/{settings.historical_storage_bucket}/{obj_path_a}",
                params={"cb": str(time.time())},
                headers={
                    "apikey": settings.supabase_publishable_key,
                    "Authorization": f"Bearer {worker_token}",
                    "Cache-Control": "no-cache",
                },
            )
            assert post_dl.status_code in (400, 403, 404)

            # Verify extracted metadata, items, PII scrubbing, chunks, and completion status
            detail_resp = api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}", headers=headers_a)
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert detail["document"]["processing_status"] == "completed"
            assert detail["document"]["extraction_status"] == "completed"
            assert detail["document"]["indexing_status"] == "completed"
            assert detail["chunk_count"] >= 2
            assert len(detail["items"]) >= 1
            assert "Confidential Test Client" not in (detail["extraction"]["customer_summary_redacted"] or "")

            # Verify source artifact download matches SHA-256 identically
            file_resp = api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}/file", headers=headers_a)
            assert file_resp.status_code == 200
            assert hashlib.sha256(file_resp.content).hexdigest() == hashlib.sha256(pdf_valid).hexdigest()

            # 5. Human review correction + defensive date handling + owner approval + hybrid search + HNSW pgvector
            cur_ver = detail["document"]["version"]
            # Malformed date rejected (422)
            assert api_client.put(
                f"/api/v1/historical-documents/{pdf_doc_id}/review",
                headers=headers_a,
                json={"expected_version": cur_ver, "metadata": {"quotation_date_normalized": "2026-02-30"}, "items": []},
            ).status_code == 422
            # Blank date preserves existing date cleanly
            save_rev = api_client.put(
                f"/api/v1/historical-documents/{pdf_doc_id}/review",
                headers=headers_a,
                json={
                    "expected_version": cur_ver,
                    "metadata": {"quotation_date_normalized": "   "},
                    "items": [
                        {
                            "item_category": "material",
                            "description": "4 Core 16 sq mm Copper Armoured Cable XLPE",
                            "brand": "Polycab",
                            "quantity_normalized": "100",
                            "unit_normalized": "Mtr",
                            "unit_rate_normalized": "475.00",
                            "line_amount_normalized": "47500.00",
                            "currency_code": "INR",
                            "provenance": "human_corrected",
                            "is_edited": True,
                            "needs_review": False,
                            "missing_value_flags": [],
                        }
                    ],
                    "review_notes": "Updated cable rate during live verification",
                },
            )
            assert save_rev.status_code == 200, save_rev.text
            assert save_rev.json()["indexing_status"] == "pending"
            ver_after_save = save_rev.json()["version"]

            # Outdated chunks & embeddings MUST be invalidated immediately upon edit
            detail_post_edit = api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}", headers=headers_a)
            assert detail_post_edit.status_code == 200
            assert detail_post_edit.json()["chunk_count"] == 0
            stale_probe = api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_a,
                json={"query": "4 core 16 sq mm armoured cable", "use_semantic": False, "limit": 10},
            )
            assert stale_probe.status_code == 200
            assert not any(
                r["document_id"] == str(pdf_doc_id) for r in stale_probe.json()["results"]
            ), "Stale pre-edit chunks leaked after save_historical_extraction_review"

            app_resp = api_client.post(
                f"/api/v1/historical-documents/{pdf_doc_id}/decision",
                headers=headers_a,
                json={"decision": "approved", "expected_version": ver_after_save, "review_notes": "Live approved"},
            )
            assert app_resp.status_code == 200, app_resp.text
            assert app_resp.json()["review_status"] == "approved"

            # Approve prior to re-indexing MUST still keep stale 450.00 rate out of search
            stale_probe_post_app = api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_a,
                json={"query": "4 core 16 sq mm armoured cable", "use_semantic": False, "limit": 10},
            )
            assert stale_probe_post_app.status_code == 200
            assert not any(r["document_id"] == str(pdf_doc_id) for r in stale_probe_post_app.json()["results"])

            # Re-index via indexing_only so edited INR 475.00 rate becomes searchable without clobbering human edits
            reindex_resp = api_client.post(
                f"/api/v1/historical-documents/{pdf_doc_id}/retry",
                headers=headers_a,
                json={"stage": "indexing_only", "external_ai_authorized": True},
            )
            assert reindex_resp.status_code == 200, reindex_resp.text

            async def _reindex_pdf() -> None:
                sb = SupabaseRestClient(settings)
                try:
                    ok_re = await _run_worker_once_for_doc(
                        settings=settings,
                        provider=fake_provider,
                        worker_token=worker_token,
                        worker_uid=worker_uid,
                        worker_id="live-worker-reindex",
                        target_doc_id=pdf_doc_id,
                        supabase=sb,
                    )
                    assert ok_re
                finally:
                    await SupabaseRestClient.aclose_all()

            anyio.run(_reindex_pdf)

            # Search across BOTH approved/re-indexed PDF (475.00 only!) and unreviewed DOCX (verifies is_trusted_approved & unreviewed_warning + pgvector)
            search_pdf = api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_a,
                json={"query": "4 core 16 sq mm armoured cable", "use_semantic": True, "limit": 5},
            )
            assert search_pdf.status_code == 200, search_pdf.text
            s_data = search_pdf.json()
            assert s_data["semantic_search_used"] is True
            assert s_data["total"] >= 1
            pdf_hits = [r for r in s_data["results"] if r["document_id"] == str(pdf_doc_id)]
            assert pdf_hits
            assert all(r["is_trusted_approved"] is True and r["unreviewed_warning"] is None for r in pdf_hits)
            assert any("475.00" in r["normalized_content"] for r in pdf_hits)
            assert all("450.00" not in r["normalized_content"] for r in pdf_hits)

            search_docx = api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_a,
                json={"query": "11kV VCB HT Panel Installation", "use_semantic": True, "limit": 5},
            )
            assert search_docx.status_code == 200
            sd_data = search_docx.json()
            assert sd_data["total"] >= 1
            assert any(r["document_id"] == str(docx_doc_id) and r["is_trusted_approved"] is False and r["unreviewed_warning"] for r in sd_data["results"])

            # 6. Retry -> Worker expired-lease recovery -> WorkerLeaseLostError abort -> Cancellation -> Heartbeat security
            retry_resp = api_client.post(
                f"/api/v1/historical-documents/{pdf_doc_id}/retry",
                headers=headers_a,
                json={"stage": "full_pipeline", "external_ai_authorized": False},
            )
            assert retry_resp.status_code == 200
            retried_job_id = retry_resp.json()["job"]["id"]

            # Key isolation: AI key MUST NOT claim worker job
            exp = int(time.time()) + 120
            ai_sec = validate_ai_signing_secret(settings.ai_usage_attestation_secret)
            w_sec = validate_worker_signing_secret(settings.normalized_historical_worker_secret)
            ai_kid = settings.ai_usage_attestation_key_id.strip() or "ai-v1"
            w_kid = settings.historical_worker_key_id.strip() or "w1"
            bad_claim = http.post(
                f"{base_url}/rest/v1/rpc/claim_historical_processing_job",
                headers=_rest_headers(settings, worker_token),
                json={
                    "p_worker_id": "forged-ai-key",
                    "p_lease_seconds": 120,
                    "p_per_tenant_limit": 2,
                    "p_expires_at_epoch": exp,
                    "p_key_id": ai_kid,
                    "p_attestation_hmac": sign_hmac_sha256_hex(
                        ai_sec,
                        build_worker_claim_canonical_message(
                            key_id=ai_kid,
                            worker_user_id=worker_uid,
                            worker_id="forged-ai-key",
                            lease_seconds=120,
                            per_tenant_limit=2,
                            expires_at_epoch=exp,
                        ),
                    ),
                },
            )
            assert bad_claim.status_code in (401, 403)

            # Claim retried job -> test scoped Storage read DURING lease -> valid heartbeat -> cancel -> heartbeat rejected
            claimed_live = anyio.run(
                lambda: SupabaseRestClient(settings).claim_historical_processing_job_rpc(
                    worker_id="worker-hb-check",
                    lease_seconds=120,
                    per_tenant_limit=2,
                    expires_at_epoch=exp,
                    key_id=w_kid,
                    attestation_hmac=sign_hmac_sha256_hex(
                        w_sec,
                        build_worker_claim_canonical_message(
                            key_id=w_kid,
                            worker_user_id=worker_uid,
                            worker_id="worker-hb-check",
                            lease_seconds=120,
                            per_tenant_limit=2,
                            expires_at_epoch=exp,
                        ),
                    ),
                    worker_token=worker_token,
                )
            )
            assert claimed_live and claimed_live["job"]["id"] == retried_job_id

            leased_dl = http.get(
                f"{base_url}/storage/v1/object/authenticated/{settings.historical_storage_bucket}/{obj_path_a}",
                headers={"apikey": settings.supabase_publishable_key, "Authorization": f"Bearer {worker_token}"},
            )
            assert leased_dl.status_code == 200

            # Wrong worker_id rejected on heartbeat (0019 hardening)
            bad_hb = http.post(
                f"{base_url}/rest/v1/rpc/heartbeat_historical_processing_job",
                headers=_rest_headers(settings, worker_token),
                json={
                    "p_job_id": retried_job_id,
                    "p_worker_id": "worker-spoof-id",
                    "p_lease_seconds": 120,
                    "p_progress_pct": 25,
                    "p_progress_message": "Spoof",
                    "p_expires_at_epoch": exp,
                    "p_key_id": w_kid,
                    "p_attestation_hmac": sign_hmac_sha256_hex(
                        w_sec,
                        build_worker_heartbeat_canonical_message(
                            key_id=w_kid,
                            worker_user_id=worker_uid,
                            job_id=UUID(retried_job_id),
                            worker_id="worker-spoof-id",
                            lease_seconds=120,
                            progress_pct=25,
                            expires_at_epoch=exp,
                        ),
                    ),
                },
            )
            assert bad_hb.status_code in (401, 403)

            # Admin cancels active job -> WorkerLeaseLostError / 409 heartbeat rejection cleanly verified
            assert api_client.post(f"/api/v1/historical-documents/{pdf_doc_id}/cancel", headers=headers_a).status_code == 200
            can_hb = http.post(
                f"{base_url}/rest/v1/rpc/heartbeat_historical_processing_job",
                headers=_rest_headers(settings, worker_token),
                json={
                    "p_job_id": retried_job_id,
                    "p_worker_id": "worker-hb-check",
                    "p_lease_seconds": 120,
                    "p_progress_pct": 30,
                    "p_progress_message": "After cancel",
                    "p_expires_at_epoch": exp,
                    "p_key_id": w_kid,
                    "p_attestation_hmac": sign_hmac_sha256_hex(
                        w_sec,
                        build_worker_heartbeat_canonical_message(
                            key_id=w_kid,
                            worker_user_id=worker_uid,
                            job_id=UUID(retried_job_id),
                            worker_id="worker-hb-check",
                            lease_seconds=120,
                            progress_pct=30,
                            expires_at_epoch=exp,
                        ),
                    ),
                },
            )
            assert can_hb.status_code in (409, 500)
            if can_hb.status_code == 500:
                assert can_hb.json().get("code") == "40001"

            # FastAPI SupabaseRestClient wrapper maps PostgreSQL SQLSTATE 40001 cleanly to HTTP 409
            with pytest.raises(HTTPException) as sb_hb_err:
                anyio.run(
                    lambda: SupabaseRestClient(settings).heartbeat_historical_processing_job_rpc(
                        job_id=UUID(retried_job_id),
                        worker_id="worker-hb-check",
                        lease_seconds=120,
                        progress_pct=30,
                        progress_message="After cancel",
                        expires_at_epoch=exp,
                        key_id=w_kid,
                        attestation_hmac=sign_hmac_sha256_hex(
                            w_sec,
                            build_worker_heartbeat_canonical_message(
                                key_id=w_kid,
                                worker_user_id=worker_uid,
                                job_id=UUID(retried_job_id),
                                worker_id="worker-hb-check",
                                lease_seconds=120,
                                progress_pct=30,
                                expires_at_epoch=exp,
                            ),
                        ),
                        worker_token=worker_token,
                    )
                )
            assert sb_hb_err.value.status_code == 409

            # DB-level worker_record_ai_usage_begin bounds (0019 hardening)
            bad_ai_begin = http.post(
                f"{base_url}/rest/v1/rpc/worker_record_ai_usage_begin",
                headers=_rest_headers(settings, worker_token),
                json={
                    "p_job_id": retried_job_id,
                    "p_request_id": str(uuid4()),
                    "p_operation_type": "embedding",
                    "p_provider": "gemini",
                    "p_model": "gemini-embedding-001",
                    "p_reserved_tokens": -10,
                    "p_lease_seconds": 90,
                    "p_expires_at_epoch": exp,
                    "p_ai_key_id": ai_kid,
                    "p_ai_attestation_hmac": "sig",
                    "p_worker_key_id": w_kid,
                    "p_worker_attestation_hmac": "wsig",
                },
            )
            assert bad_ai_begin.status_code == 400

            # 7. Cross-Tenant Isolation, Direct PostgREST Mutation Rejection & RBAC
            assert api_client.get("/api/v1/historical-documents", headers=headers_b_cross).status_code == 403
            assert api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_b_cross,
                json={"query": "armoured cable"},
            ).status_code == 403
            assert api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}/file", headers=headers_b_cross).status_code == 403

            for tbl in (
                "historical_documents",
                "historical_quotation_extractions",
                "historical_quotation_items",
                "historical_processing_jobs",
                "historical_document_chunks",
                "historical_chunk_embeddings",
            ):
                assert http.get(
                    f"{base_url}/rest/v1/{tbl}",
                    params={"company_id": f"eq.{comp_a_id}"},
                    headers=_rest_headers(settings, token_b),
                ).json() == []
                mut = http.post(
                    f"{base_url}/rest/v1/{tbl}",
                    headers=_rest_headers(settings, token_a),
                    json={"company_id": comp_a_id},
                )
                assert mut.status_code in (401, 403)

            user_c = _load_extra_unassigned_creds(env)
            if user_c is not None:
                token_c, _ = _supabase_sign_in(http, settings, user_c[0], user_c[1])
                assert api_client.get(
                    "/api/v1/historical-documents",
                    headers={"Authorization": f"Bearer {token_c}", "X-Company-ID": comp_a_id},
                ).status_code == 403

            # RBAC: Estimator vs Viewer on Tenant A
            assert http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a, prefer="return=representation"),
                json={"company_id": comp_a_id, "user_id": user_b_id, "role": "estimator"},
            ).status_code in (200, 201)
            assert api_client.get("/api/v1/historical-documents", headers=headers_b_cross).status_code == 200
            assert api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_b_cross,
                json={"query": "11kV VCB"},
            ).status_code == 200
            assert api_client.post(
                "/api/v1/historical-documents",
                headers=headers_b_cross,
                files={"file": ("est.pdf", pdf_valid, "application/pdf")},
            ).status_code == 403
            assert api_client.post(
                f"/api/v1/historical-documents/{docx_doc_id}/decision",
                headers=headers_b_cross,
                json={"decision": "approved", "expected_version": 2},
            ).status_code == 403
            assert api_client.delete(
                f"/api/v1/historical-documents/{docx_doc_id}?confirm=true",
                headers=headers_b_cross,
            ).status_code == 403

            # Viewer read-only
            assert http.patch(
                f"{base_url}/rest/v1/company_members",
                params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                headers=_rest_headers(settings, token_a),
                json={"role": "viewer"},
            ).status_code in (200, 204)
            assert api_client.get("/api/v1/historical-documents", headers=headers_b_cross).status_code == 200
            assert api_client.put(
                f"/api/v1/historical-documents/{docx_doc_id}/review",
                headers=headers_b_cross,
                json={"expected_version": 3, "metadata": {}, "items": []},
            ).status_code == 403

            # Owner rejects DOCX extraction -> verify rejected docs are excluded from hybrid search
            docx_ver_resp = api_client.get(f"/api/v1/historical-documents/{docx_doc_id}", headers=headers_a)
            assert docx_ver_resp.status_code == 200
            rej = api_client.post(
                f"/api/v1/historical-documents/{docx_doc_id}/decision",
                headers=headers_a,
                json={
                    "decision": "rejected",
                    "expected_version": docx_ver_resp.json()["document"]["version"],
                    "review_notes": "Rejected during live verification",
                },
            )
            assert rej.status_code == 200 and rej.json()["review_status"] == "rejected"
            rej_search = api_client.post(
                "/api/v1/historical-documents/search",
                headers=headers_a,
                json={"query": "11kV VCB HT Panel Installation", "use_semantic": False, "limit": 10},
            )
            assert rej_search.status_code == 200
            assert not any(
                r["document_id"] == str(docx_doc_id) for r in rej_search.json()["results"]
            ), "Rejected documents must never appear in hybrid search results"

            # 8. Archive, Restore & Permanent Deletion + Storage Object Cleanup Verification
            arch = api_client.post(f"/api/v1/historical-documents/{pdf_doc_id}/archive", headers=headers_a)
            assert arch.status_code == 200 and arch.json()["is_active"] is False
            rest = api_client.post(f"/api/v1/historical-documents/{pdf_doc_id}/restore", headers=headers_a)
            assert rest.status_code == 200 and rest.json()["is_active"] is True
            assert api_client.delete(f"/api/v1/historical-documents/{pdf_doc_id}", headers=headers_a).status_code == 400
            deleted = api_client.delete(f"/api/v1/historical-documents/{pdf_doc_id}?confirm=true", headers=headers_a)
            assert deleted.status_code == 200 and deleted.json()["storage_cleaned"] is True
            assert api_client.get(f"/api/v1/historical-documents/{pdf_doc_id}", headers=headers_a).status_code == 404
            list_after_del = http.post(
                f"{base_url}/storage/v1/object/list/{settings.historical_storage_bucket}",
                headers=_rest_headers(settings, token_a),
                json={"prefix": f"{comp_a_id}/historical/{pdf_doc_id}"},
            )
            assert list_after_del.status_code == 200 and list_after_del.json() == []
            get_deleted_status = 200
            for _ in range(8):
                get_deleted_status = http.get(
                    f"{base_url}/storage/v1/object/authenticated/{settings.historical_storage_bucket}/{obj_path_a}",
                    params={"cb": f"{time.time():.6f}"},
                    headers={
                        "apikey": settings.supabase_publishable_key,
                        "Authorization": f"Bearer {token_a}",
                        "Cache-Control": "no-cache",
                    },
                ).status_code
                if get_deleted_status in (400, 404):
                    break
                time.sleep(0.5)
            assert get_deleted_status in (400, 404)
        finally:
            if comp_a_id and user_b_id:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a_id}", "user_id": f"eq.{user_b_id}"},
                    headers=_rest_headers(settings, token_a),
                )
            if comp_a_id and headers_a:
                _cleanup_company_historical_docs(api_client, headers_a)
            if comp_b_id and headers_b:
                _cleanup_company_historical_docs(api_client, headers_b)
