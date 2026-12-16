"""Targeted security & integrity tests for trusted quotation document attestation and orphan cleanup."""

import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import hmac
import hashlib
from uuid import UUID, uuid4

from fastapi import HTTPException
import pytest

from app.core.config import Settings, get_settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.quotation_attestation import (
    build_attempt_canonical_message,
    build_finalization_canonical_message,
    canonical_json,
    canonical_json_sha256,
    sign_hmac_sha256_hex,
    validate_signing_secret,
    verify_hmac_sha256_hex,
)
from tests.test_quotations_lifecycle_payments_api import (
    COMPANY_A,
    COMPANY_B,
    TEST_ATTESTATION_KEY_ID,
    TEST_ATTESTATION_SECRET,
    USER_ESTIMATOR,
    USER_OUTSIDER,
    USER_OWNER,
    FakeLifecycleDB,
    FakeLifecycleSupabaseClient,
    _client,
    _draft_payload,
)
from fastapi.testclient import TestClient


def test_canonical_json_and_hmac_binding_sensitivity() -> None:
    sample_a = {"b": 2, "a": "₹100.00", "nested": {"z": True, "a": [1, 2, None]}}
    sample_b = {"nested": {"a": [1, 2, None], "z": True}, "a": "₹100.00", "b": 2}
    assert canonical_json(sample_a) == canonical_json(sample_b)
    assert canonical_json_sha256(sample_a) == canonical_json_sha256(sample_b)

    # RFC 2104 known verification parity
    expected_rfc = hmac.new(
        TEST_ATTESTATION_SECRET.encode("utf-8"),
        b"wirequote-test-vector",
        hashlib.sha256,
    ).hexdigest()
    assert sign_hmac_sha256_hex(TEST_ATTESTATION_SECRET, "wirequote-test-vector") == expected_rfc
    assert verify_hmac_sha256_hex(TEST_ATTESTATION_SECRET, "wirequote-test-vector", expected_rfc)

    with pytest.raises(HTTPException) as exc:
        validate_signing_secret("short")
    assert exc.value.status_code == 503
    assert "short" not in str(exc.value.detail)


def test_security_rejections_attestation_replay_tampering_and_cleanup() -> None:
    db = FakeLifecycleDB()
    owner = _client(db, USER_OWNER)
    estimator = _client(db, USER_ESTIMATOR)
    fake_owner = FakeLifecycleSupabaseClient(db)
    fake_outsider = FakeLifecycleSupabaseClient(db)
    h_a = {"X-Company-ID": str(COMPANY_A)}

    # Create draft quote (v1)
    created = owner.post("/api/v1/quotations", headers=h_a, json=_draft_payload())
    assert created.status_code == 201
    qid = UUID(created.json()["id"])

    # 1. Missing server secret blocks finalization with 503 and never leaks secret config
    no_secret_settings = Settings(_env_file=None, quotation_attestation_secret=None)
    app_no_sec = create_app(no_secret_settings)
    app_no_sec.dependency_overrides[get_settings] = lambda: no_secret_settings
    app_no_sec.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=USER_OWNER, email="owner@example.com", role="authenticated", access_token=f"{USER_OWNER}:tok", claims={}
    )
    from app.services.supabase_rest import get_supabase_rest_client

    app_no_sec.dependency_overrides[get_supabase_rest_client] = lambda: fake_owner
    c_no_sec = TestClient(app_no_sec)
    res_no_sec = c_no_sec.post(f"/api/v1/quotations/{qid}/finalize", headers=h_a, json={"expected_version": 1})
    assert res_no_sec.status_code == 503
    assert TEST_ATTESTATION_SECRET not in res_no_sec.text

    # 2. Unauthorized direct artifact upload without an authorized server attempt is rejected (403)
    bogus_aid = uuid4()
    bogus_pdf = f"{COMPANY_A}/quotations/{qid}/final/{bogus_aid}/quotation.pdf"
    with pytest.raises(HTTPException) as exc_up:
        asyncio.run(
            fake_owner.upload_storage_object(
                bogus_pdf, b"%PDF-fake", "application/pdf", f"{USER_OWNER}:tok", bucket="quotation-documents"
            )
        )
    assert exc_up.value.status_code == 403

    # 3. Direct finalization attempt with forged attempt HMAC is rejected (403)
    exp_future = int(datetime.now(timezone.utc).timestamp()) + 300
    att_id = uuid4()
    pdf_p = f"{COMPANY_A}/quotations/{qid}/final/{att_id}/quotation.pdf"
    docx_p = f"{COMPANY_A}/quotations/{qid}/final/{att_id}/quotation.docx"
    with pytest.raises(HTTPException) as exc_att:
        asyncio.run(
            fake_owner.begin_quotation_finalization_attempt_rpc(
                company_id=COMPANY_A,
                quotation_id=qid,
                expected_version=1,
                attempt_id=att_id,
                pdf_storage_path=pdf_p,
                docx_storage_path=docx_p,
                expires_at_epoch=exp_future,
                key_id=TEST_ATTESTATION_KEY_ID,
                attempt_hmac="0" * 64,
                access_token=f"{USER_OWNER}:tok",
            )
        )
    assert exc_att.value.status_code == 403

    # 4. Expired attempt expiration is rejected
    exp_past = int(datetime.now(timezone.utc).timestamp()) - 10
    expired_hmac = sign_hmac_sha256_hex(
        TEST_ATTESTATION_SECRET,
        build_attempt_canonical_message(
            key_id=TEST_ATTESTATION_KEY_ID,
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id,
            pdf_storage_path=pdf_p,
            docx_storage_path=docx_p,
            expires_at_epoch=exp_past,
        ),
    )
    with pytest.raises(HTTPException) as exc_exp:
        asyncio.run(
            fake_owner.begin_quotation_finalization_attempt_rpc(
                company_id=COMPANY_A,
                quotation_id=qid,
                expected_version=1,
                attempt_id=att_id,
                pdf_storage_path=pdf_p,
                docx_storage_path=docx_p,
                expires_at_epoch=exp_past,
                key_id=TEST_ATTESTATION_KEY_ID,
                attempt_hmac=expired_hmac,
                access_token=f"{USER_OWNER}:tok",
            )
        )
    assert exc_exp.value.status_code == 422

    # 5. Legitimate pending attempt + direct finalization checks: forged HMAC, modified hash, modified snapshot, cross-tenant replay
    valid_att_hmac = sign_hmac_sha256_hex(
        TEST_ATTESTATION_SECRET,
        build_attempt_canonical_message(
            key_id=TEST_ATTESTATION_KEY_ID,
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id,
            pdf_storage_path=pdf_p,
            docx_storage_path=docx_p,
            expires_at_epoch=exp_future,
        ),
    )
    asyncio.run(
        fake_owner.begin_quotation_finalization_attempt_rpc(
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id,
            pdf_storage_path=pdf_p,
            docx_storage_path=docx_p,
            expires_at_epoch=exp_future,
            key_id=TEST_ATTESTATION_KEY_ID,
            attempt_hmac=valid_att_hmac,
            access_token=f"{USER_OWNER}:tok",
        )
    )
    asyncio.run(
        fake_owner.upload_storage_object(
            pdf_p, b"%PDF-legit", "application/pdf", f"{USER_OWNER}:tok", bucket="quotation-documents"
        )
    )
    asyncio.run(
        fake_owner.upload_storage_object(
            docx_p,
            b"PK-docx-legit",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{USER_OWNER}:tok",
            bucket="quotation-documents",
        )
    )

    snap_payload = {"quotation_id": str(qid), "quotation_number": created.json()["quotation_number"], "status": "sent", "grand_total": "2950.00"}
    tpl_snap = {"id": "t1", "layout_key": "classic_contractor"}
    comp_snap = {"id": str(COMPANY_A), "name": "Apex Electricals Pvt Ltd"}
    cust_snap = {"id": "c1", "name": "Metro Builders"}
    adv_snap = {"grand_total": "2950.00"}
    snap_dig = canonical_json_sha256(snap_payload)
    tb_dig = canonical_json_sha256({"company": comp_snap, "template": tpl_snap})
    pdf_sha = hashlib.sha256(b"%PDF-legit").hexdigest()
    docx_sha = hashlib.sha256(b"PK-docx-legit").hexdigest()

    valid_fin_hmac = sign_hmac_sha256_hex(
        TEST_ATTESTATION_SECRET,
        build_finalization_canonical_message(
            key_id=TEST_ATTESTATION_KEY_ID,
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id,
            pdf_storage_path=pdf_p,
            docx_storage_path=docx_p,
            pdf_sha256=pdf_sha,
            docx_sha256=docx_sha,
            pdf_size_bytes=len(b"%PDF-legit"),
            docx_size_bytes=len(b"PK-docx-legit"),
            snapshot_digest=snap_dig,
            template_branding_digest=tb_dig,
            expires_at_epoch=exp_future,
        ),
    )

    base_rpc = {
        "p_company_id": str(COMPANY_A),
        "p_quotation_id": str(qid),
        "p_expected_version": 1,
        "p_attempt_id": str(att_id),
        "p_expires_at_epoch": exp_future,
        "p_key_id": TEST_ATTESTATION_KEY_ID,
        "p_snapshot_digest": snap_dig,
        "p_template_branding_digest": tb_dig,
        "p_attestation_hmac": valid_fin_hmac,
        "p_snapshot_payload": snap_payload,
        "p_template_snapshot": tpl_snap,
        "p_company_snapshot": comp_snap,
        "p_customer_snapshot": cust_snap,
        "p_advance_balance_snapshot": adv_snap,
        "p_document_generator_version": "3.6.0",
        "p_pdf_storage_path": pdf_p,
        "p_pdf_sha256": pdf_sha,
        "p_pdf_size_bytes": len(b"%PDF-legit"),
        "p_docx_storage_path": docx_p,
        "p_docx_sha256": docx_sha,
        "p_docx_size_bytes": len(b"PK-docx-legit"),
    }

    # Modified hash -> rejected (403)
    tampered_hash = {**base_rpc, "p_pdf_sha256": "c" * 64}
    with pytest.raises(HTTPException) as exc_h:
        asyncio.run(fake_owner.finalize_and_issue_quotation_rpc(tampered_hash, f"{USER_OWNER}:tok"))
    assert exc_h.value.status_code == 403

    # Modified snapshot payload -> rejected (403)
    tampered_snap = {**base_rpc, "p_snapshot_payload": {**snap_payload, "grand_total": "1.00"}}
    with pytest.raises(HTTPException) as exc_s:
        asyncio.run(fake_owner.finalize_and_issue_quotation_rpc(tampered_snap, f"{USER_OWNER}:tok"))
    assert exc_s.value.status_code == 403

    # Cross-tenant replay -> rejected (404/403)
    cross_tenant = {**base_rpc, "p_company_id": str(COMPANY_B)}
    with pytest.raises(HTTPException) as exc_ct:
        asyncio.run(fake_outsider.finalize_and_issue_quotation_rpc(cross_tenant, f"{USER_OUTSIDER}:tok"))
    assert exc_ct.value.status_code in {403, 404}

    # Overwrite pending uploaded file (`x-upsert: false`) -> rejected (409)
    with pytest.raises(HTTPException) as exc_ov:
        asyncio.run(
            fake_owner.upload_storage_object(
                pdf_p, b"%PDF-overwrite", "application/pdf", f"{USER_OWNER}:tok", bucket="quotation-documents"
            )
        )
    assert exc_ov.value.status_code == 409

    # 6. Excessive concurrent pending attempts blocked (429), then abandoned cleanup succeeds and allows safe retry!
    att_id_2 = uuid4()
    pdf_p_2 = f"{COMPANY_A}/quotations/{qid}/final/{att_id_2}/quotation.pdf"
    docx_p_2 = f"{COMPANY_A}/quotations/{qid}/final/{att_id_2}/quotation.docx"
    hmac_2 = sign_hmac_sha256_hex(
        TEST_ATTESTATION_SECRET,
        build_attempt_canonical_message(
            key_id=TEST_ATTESTATION_KEY_ID,
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id_2,
            pdf_storage_path=pdf_p_2,
            docx_storage_path=docx_p_2,
            expires_at_epoch=exp_future,
        ),
    )
    asyncio.run(
        fake_owner.begin_quotation_finalization_attempt_rpc(
            company_id=COMPANY_A,
            quotation_id=qid,
            expected_version=1,
            attempt_id=att_id_2,
            pdf_storage_path=pdf_p_2,
            docx_storage_path=docx_p_2,
            expires_at_epoch=exp_future,
            key_id=TEST_ATTESTATION_KEY_ID,
            attempt_hmac=hmac_2,
            access_token=f"{USER_OWNER}:tok",
        )
    )
    # 3rd concurrent pending attempt hits limit (429)
    res_3rd = owner.post(f"/api/v1/quotations/{qid}/finalize", headers=h_a, json={"expected_version": 1})
    assert res_3rd.status_code == 429

    # Mark both abandoned/failed and sweep via cleanup endpoint
    for aid in (att_id, att_id_2):
        asyncio.run(
            fake_owner.abandon_quotation_finalization_attempt_rpc(
                company_id=COMPANY_A,
                quotation_id=qid,
                attempt_id=aid,
                status_value="failed",
                access_token=f"{USER_OWNER}:tok",
            )
        )
    cleanup_res = owner.post(f"/api/v1/quotations/{qid}/finalize/cleanup", headers=h_a)
    assert cleanup_res.status_code == 200
    assert cleanup_res.json()["cleaned_attempts"] == 2
    assert f"quotation-documents:{pdf_p}" not in db.storage

    # 7. Safe retry via FastAPI now succeeds cleanly; finalized artifacts cannot be overwritten or deleted
    fin_ok = estimator.post(f"/api/v1/quotations/{qid}/finalize", headers=h_a, json={"expected_version": 1})
    assert fin_ok.status_code == 200
    assert fin_ok.json()["status"] == "sent"
    assert fin_ok.json()["is_finalized"] is True

    # Stale version replay fails (409)
    assert owner.post(f"/api/v1/quotations/{qid}/finalize", headers=h_a, json={"expected_version": 1}).status_code == 409

    # Deleting finalized storage artifact MUST be blocked (403)
    snap = owner.get(f"/api/v1/quotations/{qid}/snapshot", headers=h_a).json()
    final_pdf_key = next(k for k in db.storage if k.startswith(f"quotation-documents:{COMPANY_A}/quotations/{qid}/final/") and k.endswith("/quotation.pdf"))
    final_pdf_path = final_pdf_key.split(":", 1)[1]
    with pytest.raises(HTTPException) as exc_del:
        asyncio.run(fake_owner.delete_storage_object(final_pdf_path, f"{USER_OWNER}:tok", bucket="quotation-documents"))
    assert exc_del.value.status_code == 403
    assert len(snap["pdf_sha256"]) == 64

    # 8. Deferred revision rule: creating -R2 draft from 'sent' R1 does NOT prematurely supersede R1!
    rev = estimator.post(f"/api/v1/quotations/{qid}/revisions", headers=h_a, json={"expected_version": 2})
    assert rev.status_code == 201
    r2_id = rev.json()["id"]
    assert rev.json()["status"] == "draft"
    assert owner.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["status"] == "sent"

    # Once -R2 is finalized, unpaid 'sent' R1 transitions cleanly to 'superseded'
    fin_r2 = estimator.post(f"/api/v1/quotations/{r2_id}/finalize", headers=h_a, json={"expected_version": 1})
    assert fin_r2.status_code == 200
    assert fin_r2.json()["status"] == "sent"
    assert owner.get(f"/api/v1/quotations/{qid}", headers=h_a).json()["status"] == "superseded"
