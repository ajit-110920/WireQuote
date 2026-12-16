"""Real Supabase integration tests for Milestone 3.6 lifecycle, revisions, payments, snapshots & RBAC."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx2
import pytest

from app.main import create_app
from app.services.quotation_attestation import (
    build_attempt_canonical_message,
    sign_hmac_sha256_hex,
)
from app.services.quotation_document_data import sha256_hex
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


def _ensure_m36_customer(api_client: TestClient, token: str, company_id: str, name: str) -> str:
    headers = {"Authorization": f"Bearer {token}", "X-Company-ID": company_id}
    existing = (
        api_client.get(f"/api/v1/customers?status=all&search={name}", headers=headers)
        .json()
        .get("items", [])
    )
    if existing:
        cust = existing[0]
        if not cust.get("is_active", True):
            api_client.post(f"/api/v1/customers/{cust['id']}/restore", headers=headers)
        return str(cust["id"])
    created = api_client.post(
        "/api/v1/customers",
        headers=headers,
        json={"customer_type": "business", "name": name, "state": "Maharashtra"},
    )
    assert created.status_code == 201
    return str(created.json()["id"])


@pytest.mark.live_supabase
def test_live_quotation_lifecycle_payments_snapshots_and_isolation() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live Supabase E2E credentials not configured in frontend/.env.e2e.")
    settings, env = ctx
    assert settings.normalized_supabase_url

    with httpx2.Client(timeout=30.0) as http:
        token_a, user_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, _user_b = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )

        # Confirm migrations 0012 & 0013 have been applied remotely; skip clearly otherwise
        probe_12 = http.get(
            f"{settings.normalized_supabase_url}/rest/v1/quotation_payments",
            params={"select": "id", "limit": "1"},
            headers=_rest_headers(settings, token_a),
        )
        probe_13 = http.get(
            f"{settings.normalized_supabase_url}/rest/v1/quotation_document_snapshots",
            params={"select": "id", "limit": "1"},
            headers=_rest_headers(settings, token_a),
        )
        if probe_12.status_code == 404 or "quotation_payments" in probe_12.text:
            pytest.skip("Migration 0012_quotation_lifecycle_advance_payments.sql not yet applied remotely.")
        if probe_13.status_code == 404 or "quotation_document_snapshots" in probe_13.text:
            pytest.skip("Migration 0013_quotation_immutable_snapshots.sql not yet applied remotely.")

        app = create_app(settings)
        with TestClient(app) as api_client:
            comp_a = _ensure_company(api_client, token_a, "WireQuote E2E Primary", "E2P-")
            comp_b = _ensure_company(api_client, token_b, "WireQuote E2E Tenant B", "E2TB-")
            cust_a = _ensure_m36_customer(api_client, token_a, comp_a, "WireQuote M36 Customer")
            h_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a}
            h_b = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_b}
            base_url = settings.normalized_supabase_url

            # 0. Verify non-privileged callers cannot read attempt table or signing secrets via PostgREST
            assert http.get(
                f"{base_url}/rest/v1/quotation_finalization_attempts",
                headers=_rest_headers(settings, token_a),
            ).status_code in (401, 403, 404)

            # 1. Create draft quotation with 40% requested advance & non-ASCII rupee symbol (tests canonical JSON UTF-8 parity)
            created = api_client.post(
                "/api/v1/quotations",
                headers=h_a,
                json={
                    "customer_id": cust_a,
                    "title": f"M36 Live Substation ₹ {uuid4().hex[:6]}",
                    "quotation_date": "2026-12-15",
                    "validity_date": "2027-01-14",
                    "company_state": "Maharashtra",
                    "place_of_supply_state": "Maharashtra",
                    "gst_pricing_mode": "exclusive",
                    "tax_mode": "auto",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "requested_advance_type": "percentage",
                    "requested_advance_value": "40.00",
                    "internal_notes": "LIVE_M36_SECRET_INTERNAL_NOTE",
                    "sections": [],
                    "items": [
                        {
                            "item_type": "custom",
                            "name": "MCCB Feeder Unit ₹",
                            "unit_name": "Nos",
                            "quantity": "1",
                            "unit_price": "1000.00",
                            "discount_type": "none",
                            "discount_value": "0.00",
                            "tax_treatment": "taxable",
                            "gst_rate": "18.00",
                            "sort_order": 0,
                        }
                    ],
                },
            )
            assert created.status_code == 201
            q1 = created.json()
            qid = q1["id"]
            assert Decimal(q1["grand_total"]) == Decimal("1180.00")
            assert Decimal(q1["requested_advance_amount"]) == Decimal("472.00")

            # Invalid transition draft -> accepted must be rejected before finalization
            assert api_client.post(
                f"/api/v1/quotations/{qid}/transition",
                headers=h_a,
                json={"target_status": "accepted", "expected_version": q1["version"]},
            ).status_code == 403

            # Direct unauthorized upload to quotation-documents WITHOUT server attempt must be rejected
            unauth_up = http.post(
                f"{base_url}/storage/v1/object/quotation-documents/{comp_a}/quotations/{qid}/final/{uuid4()}/quotation.pdf",
                headers={**_rest_headers(settings, token_a), "Content-Type": "application/pdf"},
                content=b"%PDF-1.4\nunauthorized",
            )
            assert unauth_up.status_code in (400, 401, 403)

            # Direct forged & expired RPC attestation calls must be rejected
            bad_att_id = uuid4()
            forged_att = http.post(
                f"{base_url}/rest/v1/rpc/begin_quotation_finalization_attempt",
                headers=_rest_headers(settings, token_a),
                json={
                    "p_company_id": comp_a,
                    "p_quotation_id": qid,
                    "p_expected_version": q1["version"],
                    "p_attempt_id": str(bad_att_id),
                    "p_pdf_storage_path": f"{comp_a}/quotations/{qid}/final/{bad_att_id}/quotation.pdf",
                    "p_docx_storage_path": f"{comp_a}/quotations/{qid}/final/{bad_att_id}/quotation.docx",
                    "p_expires_at_epoch": int(datetime.now(timezone.utc).timestamp()) + 300,
                    "p_key_id": settings.quotation_attestation_key_id,
                    "p_attempt_hmac": "0" * 64,
                },
            )
            assert forged_att.status_code in (401, 403)

            exp_att = http.post(
                f"{base_url}/rest/v1/rpc/begin_quotation_finalization_attempt",
                headers=_rest_headers(settings, token_a),
                json={
                    "p_company_id": comp_a,
                    "p_quotation_id": qid,
                    "p_expected_version": q1["version"],
                    "p_attempt_id": str(bad_att_id),
                    "p_pdf_storage_path": f"{comp_a}/quotations/{qid}/final/{bad_att_id}/quotation.pdf",
                    "p_docx_storage_path": f"{comp_a}/quotations/{qid}/final/{bad_att_id}/quotation.docx",
                    "p_expires_at_epoch": int(datetime.now(timezone.utc).timestamp()) - 30,
                    "p_key_id": settings.quotation_attestation_key_id,
                    "p_attempt_hmac": "0" * 64,
                },
            )
            assert exp_att.status_code in (400, 401, 403, 422)

            # 2. Finalize (proves live Python<->Postgres canonical JSON & HMAC parity) & verify PDF/DOCX integrity
            fin = api_client.post(
                f"/api/v1/quotations/{qid}/finalize",
                headers=h_a,
                json={"expected_version": q1["version"]},
            )
            assert fin.status_code == 200
            assert fin.json()["status"] == "sent"
            assert fin.json()["is_finalized"] is True

            snap = api_client.get(f"/api/v1/quotations/{qid}/snapshot", headers=h_a).json()
            pdf_res = api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a)
            docx_res = api_client.get(f"/api/v1/quotations/{qid}/documents/docx", headers=h_a)
            assert pdf_res.status_code == 200
            assert docx_res.status_code == 200
            assert pdf_res.headers.get("X-Document-Snapshot") == "immutable"
            assert sha256_hex(pdf_res.content) == snap["pdf_sha256"]
            assert sha256_hex(docx_res.content) == snap["docx_sha256"]

            # Historical branding/template preservation: mutate template title, confirm finalized PDF/DOCX unchanged, then restore
            templates_list = api_client.get("/api/v1/quotation-templates", headers=h_a).json().get("items", [])
            if templates_list:
                tpl = templates_list[0]
                orig_title = tpl["document_title"]
                try:
                    api_client.patch(
                        f"/api/v1/quotation-templates/{tpl['id']}",
                        headers=h_a,
                        json={"document_title": "TEMP MUTATED TITLE"},
                    )
                    pdf_after_tpl = api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a)
                    assert pdf_after_tpl.status_code == 200
                    assert sha256_hex(pdf_after_tpl.content) == snap["pdf_sha256"]
                finally:
                    api_client.patch(
                        f"/api/v1/quotation-templates/{tpl['id']}",
                        headers=h_a,
                        json={"document_title": orig_title},
                    )

            # Storage API DELETE of finalized artifact MUST be rejected & object must remain downloadable
            # Look up exact pdf_storage_path via quotation_document_snapshots PostgREST GET
            snap_row = http.get(
                f"{base_url}/rest/v1/quotation_document_snapshots",
                params={"quotation_id": f"eq.{qid}", "select": "id,pdf_storage_path"},
                headers=_rest_headers(settings, token_a),
            ).json()[0]
            del_final_resp = http.delete(
                f"{base_url}/storage/v1/object/quotation-documents/{snap_row['pdf_storage_path']}",
                headers=_rest_headers(settings, token_a),
            )
            assert del_final_resp.status_code in (400, 403, 404)
            assert sha256_hex(api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=h_a).content) == snap["pdf_sha256"]

            # Issued quotation financial immutability: direct edit / save must fail (403/409)
            assert api_client.put(
                f"/api/v1/quotations/{qid}",
                headers=h_a,
                json={
                    "customer_id": cust_a,
                    "expected_version": fin.json()["version"],
                    "title": "Tamper Finalized",
                    "quotation_date": "2026-12-15",
                    "gst_pricing_mode": "exclusive",
                    "tax_mode": "auto",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "sections": [],
                    "items": [{"item_type": "custom", "name": "Tamper", "unit_name": "Nos", "quantity": "1", "unit_price": "1.00", "discount_type": "none", "discount_value": "0.00", "tax_treatment": "taxable", "gst_rate": "18.00", "sort_order": 0}],
                },
            ).status_code in (403, 409)

            # Direct PostgREST writes to append-only ledger/snapshot/activity tables must fail
            direct_pay = http.post(
                f"{base_url}/rest/v1/quotation_payments",
                headers=_rest_headers(settings, token_a),
                json={"company_id": comp_a, "quotation_id": qid, "amount": 100, "idempotency_key": "bypass"},
            )
            assert direct_pay.status_code in (401, 403)

            direct_snap_del = http.delete(
                f"{base_url}/rest/v1/quotation_document_snapshots?id=eq.{snap['id']}",
                headers=_rest_headers(settings, token_a),
            )
            assert direct_snap_del.status_code in (401, 403)

            # 3. Cross-tenant isolation check by User B
            assert api_client.get(f"/api/v1/quotations/{qid}", headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a}).status_code == 403
            assert api_client.get(f"/api/v1/quotations/{qid}/payments", headers=h_b).status_code == 404

            # 4. Accept quotation (validates migration 0014!) & test concurrent payments + idempotency mismatch + 'balance' + reversal + viewer RBAC
            acc = api_client.post(
                f"/api/v1/quotations/{qid}/transition",
                headers=h_a,
                json={"target_status": "accepted", "expected_version": fin.json()["version"], "reason": "Confirmed"},
            )
            assert acc.status_code == 200
            assert acc.json()["status"] == "accepted"

            # Rejected invalid transition accepted -> rejected
            assert api_client.post(
                f"/api/v1/quotations/{qid}/transition",
                headers=h_a,
                json={"target_status": "rejected", "expected_version": acc.json()["version"]},
            ).status_code in (403, 409)

            def _concurrent_pay(tag: str) -> int:
                return api_client.post(
                    f"/api/v1/quotations/{qid}/payments",
                    headers=h_a,
                    json={
                        "amount": "800.00",
                        "payment_category": "advance",
                        "payment_method": "bank_transfer",
                        "notes": "SECRET_LIVE_PAY_NOTE",
                        "idempotency_key": f"m36-live-race-{tag}-{uuid4().hex[:6]}",
                    },
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = list(pool.map(_concurrent_pay, ["1", "2"]))
            assert 201 in codes and len([c for c in codes if c == 201]) == 1

            # Verify 'balance' payment category + exact idempotent replay + parameter mismatch 409
            bal_key = f"m36-live-bal-{uuid4().hex[:6]}"
            bal_payload = {
                "amount": "180.00",
                "payment_category": "balance",
                "payment_method": "upi",
                "payment_date": "2026-12-15",
                "reference_number": "UTR-BAL-1",
                "notes": "SECRET_BALANCE_NOTE",
                "idempotency_key": bal_key,
            }
            p_bal = api_client.post(f"/api/v1/quotations/{qid}/payments", headers=h_a, json=bal_payload)
            assert p_bal.status_code == 201
            assert Decimal(p_bal.json()["outstanding_balance"]) == Decimal("200.00")

            p_bal_replay = api_client.post(f"/api/v1/quotations/{qid}/payments", headers=h_a, json=bal_payload)
            assert p_bal_replay.status_code == 201
            assert p_bal_replay.json()["idempotent_replay"] is True

            p_bal_mismatch = api_client.post(
                f"/api/v1/quotations/{qid}/payments",
                headers=h_a,
                json={**bal_payload, "payment_category": "final"},
            )
            assert p_bal_mismatch.status_code == 409

            bal_pdf = api_client.get(f"/api/v1/quotations/{qid}/documents/balance-summary/pdf", headers=h_a)
            assert bal_pdf.status_code == 200
            assert b"%PDF-" in bal_pdf.content[:10]

            # Temporary viewer & estimator RBAC verification (always cleaned in finally)
            http.post(
                f"{base_url}/rest/v1/company_members",
                headers=_rest_headers(settings, token_a, prefer="return=representation"),
                json={"company_id": comp_a, "user_id": _user_b, "role": "viewer"},
            )
            try:
                viewer_h = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a}
                v_pay = api_client.get(f"/api/v1/quotations/{qid}/payments", headers=viewer_h)
                assert v_pay.status_code == 200
                assert "SECRET_LIVE_PAY_NOTE" not in v_pay.text
                assert "SECRET_BALANCE_NOTE" not in v_pay.text
                # Direct PostgREST query to quotation_payment_notes must return empty [] for viewer
                assert http.get(
                    f"{base_url}/rest/v1/quotation_payment_notes",
                    params={"company_id": f"eq.{comp_a}"},
                    headers=_rest_headers(settings, token_b),
                ).json() == []
                assert api_client.post(
                    f"/api/v1/quotations/{qid}/payments",
                    headers=viewer_h,
                    json={**bal_payload, "amount": "10.00", "idempotency_key": f"v-{uuid4().hex[:6]}"},
                ).status_code == 403
            finally:
                http.delete(
                    f"{base_url}/rest/v1/company_members",
                    params={"company_id": f"eq.{comp_a}", "user_id": f"eq.{_user_b}"},
                    headers=_rest_headers(settings, token_a),
                )

            # Reverse payments cleanly and verify reversal-of-reversal is rejected
            ledger = api_client.get(f"/api/v1/quotations/{qid}/payments", headers=h_a).json()
            rev_target_ids = [row["id"] for row in ledger["items"] if row["entry_type"] == "payment"]
            last_rev_id = None
            for pid in rev_target_ids:
                rev = api_client.post(
                    f"/api/v1/quotations/{qid}/payments/{pid}/reverse",
                    headers=h_a,
                    json={"idempotency_key": f"m36-rev-{uuid4().hex[:6]}", "reason": "Live cleanup"},
                )
                assert rev.status_code == 201
                last_rev_id = rev.json()["reversal_id"]
            assert Decimal(api_client.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["outstanding_balance"]) == Decimal("1180.00")
            if last_rev_id:
                assert api_client.post(
                    f"/api/v1/quotations/{qid}/payments/{last_rev_id}/reverse",
                    headers=h_a,
                    json={"idempotency_key": f"m36-rev-rev-{uuid4().hex[:6]}"},
                ).status_code == 404

            # 5. Create revision from accepted quotation -> accepted stays preserved & new R2 is draft
            latest_q_ver = api_client.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["version"]
            r2 = api_client.post(
                f"/api/v1/quotations/{qid}/revisions",
                headers=h_a,
                json={"expected_version": latest_q_ver},
            )
            assert r2.status_code == 201
            assert r2.json()["revision_number"] == 2
            assert api_client.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["status"] == "accepted"

            # 6. Test actual Storage API cleanup of abandoned attempt + pending deletion denial + excessive attempts guard + archived lock
            if settings.quotation_attestation_secret and len(settings.quotation_attestation_secret.strip()) >= 32:
                q_clean = api_client.post(
                    "/api/v1/quotations",
                    headers=h_a,
                    json={
                        "customer_id": cust_a,
                        "title": f"M36 Cleanup & Archive {uuid4().hex[:6]}",
                        "quotation_date": "2026-12-15",
                        "gst_pricing_mode": "exclusive",
                        "tax_mode": "auto",
                        "discount_type": "none",
                        "discount_value": "0.00",
                        "sections": [],
                        "items": [{"item_type": "custom", "name": "Temp Item", "unit_name": "Nos", "quantity": "1", "unit_price": "500.00", "discount_type": "none", "discount_value": "0.00", "tax_treatment": "taxable", "gst_rate": "18.00", "sort_order": 0}],
                    },
                ).json()
                qcid = q_clean["id"]
                att_id = uuid4()
                exp_ep = int(datetime.now(timezone.utc).timestamp()) + 300
                p_pdf = f"{comp_a}/quotations/{qcid}/final/{att_id}/quotation.pdf"
                p_docx = f"{comp_a}/quotations/{qcid}/final/{att_id}/quotation.docx"
                att_hmac = sign_hmac_sha256_hex(
                    settings.quotation_attestation_secret.strip(),
                    build_attempt_canonical_message(
                        key_id=settings.quotation_attestation_key_id,
                        company_id=UUID(comp_a),
                        quotation_id=UUID(qcid),
                        expected_version=1,
                        attempt_id=att_id,
                        pdf_storage_path=p_pdf,
                        docx_storage_path=p_docx,
                        expires_at_epoch=exp_ep,
                    ),
                )
                beg_resp = http.post(
                    f"{base_url}/rest/v1/rpc/begin_quotation_finalization_attempt",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_a,
                        "p_quotation_id": qcid,
                        "p_expected_version": 1,
                        "p_attempt_id": str(att_id),
                        "p_pdf_storage_path": p_pdf,
                        "p_docx_storage_path": p_docx,
                        "p_expires_at_epoch": exp_ep,
                        "p_key_id": settings.quotation_attestation_key_id,
                        "p_attempt_hmac": att_hmac,
                    },
                )
                assert beg_resp.status_code == 200
                up_resp = http.post(
                    f"{base_url}/storage/v1/object/quotation-documents/{p_pdf}",
                    headers={**_rest_headers(settings, token_a), "Content-Type": "application/pdf", "x-upsert": "false"},
                    content=b"%PDF-1.4\nabandoned-test",
                )
                assert up_resp.status_code in (200, 201)

                # Pending object CANNOT be deleted via Storage API while active
                assert http.delete(
                    f"{base_url}/storage/v1/object/quotation-documents/{p_pdf}",
                    headers=_rest_headers(settings, token_a),
                ).status_code in (400, 403, 404)

                # Abandon attempt -> real cleanup endpoint deletes object via Storage API
                assert http.post(
                    f"{base_url}/rest/v1/rpc/abandon_quotation_finalization_attempt",
                    headers=_rest_headers(settings, token_a),
                    json={"p_company_id": comp_a, "p_quotation_id": qcid, "p_attempt_id": str(att_id), "p_status": "failed"},
                ).status_code == 200
                cln_res = api_client.post(f"/api/v1/quotations/{qcid}/finalize/cleanup", headers=h_a)
                assert cln_res.status_code == 200
                assert cln_res.json()["cleaned_attempts"] >= 1
                assert http.get(
                    f"{base_url}/storage/v1/object/authenticated/quotation-documents/{p_pdf}",
                    headers=_rest_headers(settings, token_a),
                ).status_code in (400, 404)

                # Archive draft -> confirm archived quote cannot be finalized or modified
                api_client.post(f"/api/v1/quotations/{qcid}/archive", headers=h_a)
                assert api_client.post(
                    f"/api/v1/quotations/{qcid}/finalize",
                    headers=h_a,
                    json={"expected_version": 1},
                ).status_code == 409

            # 7. Deferred revision superseding: unpaid 'sent' quote stays 'sent' until R2 finalized
            q_sent = api_client.post(
                "/api/v1/quotations",
                headers=h_a,
                json={
                    "customer_id": cust_a,
                    "title": f"M36 Deferred Supersede {uuid4().hex[:6]}",
                    "quotation_date": "2026-12-15",
                    "gst_pricing_mode": "exclusive",
                    "tax_mode": "auto",
                    "discount_type": "none",
                    "discount_value": "0.00",
                    "sections": [],
                    "items": [{"item_type": "custom", "name": "Switch", "unit_name": "Nos", "quantity": "1", "unit_price": "200.00", "discount_type": "none", "discount_value": "0.00", "tax_treatment": "taxable", "gst_rate": "18.00", "sort_order": 0}],
                },
            ).json()
            qsid = q_sent["id"]
            fin_qs = api_client.post(f"/api/v1/quotations/{qsid}/finalize", headers=h_a, json={"expected_version": 1})
            assert fin_qs.status_code == 200
            rev_qs = api_client.post(f"/api/v1/quotations/{qsid}/revisions", headers=h_a, json={"expected_version": fin_qs.json()["version"]})
            assert rev_qs.status_code == 201
            assert api_client.get(f"/api/v1/quotations/{qsid}", headers=h_a).json()["status"] == "sent"
            fin_rev_qs = api_client.post(f"/api/v1/quotations/{rev_qs.json()['id']}/finalize", headers=h_a, json={"expected_version": 1})
            assert fin_rev_qs.status_code == 200
            assert api_client.get(f"/api/v1/quotations/{qsid}", headers=h_a).json()["status"] == "superseded"

            # 8. Duplicate, activity log & dashboard metrics, plus archive cleanup
            dup = api_client.post(
                f"/api/v1/quotations/{qid}/duplicate",
                headers=h_a,
                json={"title": "M36 Duplicate Cleanup Check"},
            )
            assert dup.status_code == 201, dup.text
            act = api_client.get(f"/api/v1/quotations/{qid}/activity", headers=h_a)
            assert act.status_code == 200 and len(act.json()["items"]) >= 3
            for cleanup_id in (r2.json()["id"], dup.json()["id"], fin_rev_qs.json()["id"]):
                api_client.post(f"/api/v1/quotations/{cleanup_id}/archive", headers=h_a)

            metrics = api_client.get("/api/v1/quotations/dashboard-metrics", headers=h_a)
            assert metrics.status_code == 200
            assert metrics.json()["counts"]["accepted_count"] >= 1
            assert user_a
