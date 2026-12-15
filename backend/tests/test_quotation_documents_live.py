"""Real Supabase integration tests for Milestone 3.5 templates, documents, RBAC & isolation."""

from io import BytesIO
from uuid import uuid4

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import httpx2
import pymupdf
import pytest

from app.main import create_app
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _rest_headers,
    _supabase_sign_in,
)


def _ensure_doc_customer(api_client: TestClient, token: str, company_id: str, name: str) -> str:
    headers = {"Authorization": f"Bearer {token}", "X-Company-ID": company_id}
    existing = api_client.get(
        f"/api/v1/customers?status=all&search={name}",
        headers=headers,
    ).json().get("items", [])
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
def test_live_quotation_documents_templates_rbac_and_tenant_isolation() -> None:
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
            http,
            settings,
            env["E2E_SECOND_USER_EMAIL"],
            env["E2E_SECOND_USER_PASSWORD"],
        )

        # Confirm 0010 migration has been applied remotely; skip clearly if unapplied
        probe = http.get(
            f"{settings.normalized_supabase_url}/rest/v1/quotation_document_templates",
            params={"select": "id", "limit": "1"},
            headers=_rest_headers(settings, token_a),
        )
        if probe.status_code == 404 or (
            probe.status_code == 400 and "quotation_document_templates" in probe.text
        ):
            pytest.skip(
                "Migration 0010_quotation_document_templates.sql is not yet applied to remote Supabase."
            )
        assert probe.status_code == 200

        app = create_app(settings)
        with TestClient(app) as api_client:
            comp_a = _ensure_company(api_client, token_a, "WireQuote E2E Primary", "E2P-")
            comp_b = _ensure_company(api_client, token_b, "WireQuote E2E Tenant B", "E2TB-")
            cust_a = _ensure_doc_customer(api_client, token_a, comp_a, "WireQuote E2E Customer")

            # Seed & list starter templates in Co A
            tpl_res = api_client.get(
                "/api/v1/quotation-templates",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert tpl_res.status_code == 200
            templates = tpl_res.json()["items"]
            assert len(templates) >= 3
            modern = next(t for t in templates if t["layout_key"] == "modern_professional")

            # Create a real quotation with confidential internal notes
            secret_note = f"LIVE_CONFIDENTIAL_NOTE_{uuid4().hex[:8]}"
            created_q = api_client.post(
                "/api/v1/quotations",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
                json={
                    "customer_id": cust_a,
                    "title": "Live Milestone 3.5 Document Verification Quote",
                    "quotation_date": "2026-12-14",
                    "company_state": "Maharashtra",
                    "place_of_supply_state": "Maharashtra",
                    "internal_notes": secret_note,
                    "sections": [],
                    "items": [
                        {
                            "item_type": "custom",
                            "name": "LT Switchgear Bay Supply",
                            "unit_name": "Set",
                            "quantity": "2.000",
                            "unit_price": "12500.00",
                            "gst_rate": "18.00",
                            "sort_order": 0,
                        }
                    ],
                },
            )
            assert created_q.status_code == 201
            quote = created_q.json()
            quote_id = quote["id"]
            quote_num = quote["quotation_number"]

            # Omitting expected_version at FastAPI MUST fail with 422
            omit_api = api_client.post(
                f"/api/v1/quotations/{quote_id}/template",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
                json={"template_id": modern["id"]},
            )
            assert omit_api.status_code == 422

            # Direct PostgREST RPC omitting, passing null, or invalid (<1) p_expected_version MUST fail with 409 (0011 guard)
            for rpc_label, extra_payload in [
                ("omitted", {}),
                ("null", {"p_expected_version": None}),
                ("zero", {"p_expected_version": 0}),
                ("negative", {"p_expected_version": -1}),
            ]:
                bad_rpc = http.post(
                    f"{settings.normalized_supabase_url}/rest/v1/rpc/set_quotation_document_template",
                    headers=_rest_headers(settings, token_a),
                    json={
                        "p_company_id": comp_a,
                        "p_quotation_id": quote_id,
                        "p_template_id": modern["id"],
                        **extra_payload,
                    },
                )
                assert bad_rpc.status_code in {409, 500} and bad_rpc.json().get("code") == "40001", (
                    f"Expected PostgREST concurrency rejection (40001) for {rpc_label} p_expected_version, "
                    f"got {bad_rpc.status_code}: {bad_rpc.text}"
                )

            # Confirm quotation data (template_id & version) remained unchanged after rejected calls
            unchanged_before = api_client.get(
                f"/api/v1/quotations/{quote_id}",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert unchanged_before.status_code == 200
            assert unchanged_before.json()["template_id"] == quote["template_id"]
            assert unchanged_before.json()["version"] == quote["version"]

            # Assign Modern template with exact expected_version -> succeeds and increments version
            assign_res = api_client.post(
                f"/api/v1/quotations/{quote_id}/template",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
                json={"template_id": modern["id"], "expected_version": quote["version"]},
            )
            assert assign_res.status_code == 200
            assert assign_res.json()["template_id"] == modern["id"]
            assert assign_res.json()["version"] == int(quote["version"]) + 1

            # Stale expected_version MUST fail at both FastAPI (409) and direct PostgREST (409) and leave row unchanged
            classic = next(t for t in templates if t["layout_key"] == "classic_contractor")
            stale_assign = api_client.post(
                f"/api/v1/quotations/{quote_id}/template",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
                json={"template_id": classic["id"], "expected_version": quote["version"]},
            )
            assert stale_assign.status_code == 409

            stale_rpc = http.post(
                f"{settings.normalized_supabase_url}/rest/v1/rpc/set_quotation_document_template",
                headers=_rest_headers(settings, token_a),
                json={
                    "p_company_id": comp_a,
                    "p_quotation_id": quote_id,
                    "p_template_id": classic["id"],
                    "p_expected_version": quote["version"],
                },
            )
            assert stale_rpc.status_code in {409, 500} and stale_rpc.json().get("code") == "40001"

            unchanged_after = api_client.get(
                f"/api/v1/quotations/{quote_id}",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert unchanged_after.status_code == 200
            assert unchanged_after.json()["template_id"] == modern["id"]
            assert unchanged_after.json()["version"] == int(quote["version"]) + 1

            # Preview & verify internal notes exclusion & exact 2dp decimals
            prev_res = api_client.get(
                f"/api/v1/quotations/{quote_id}/documents/preview",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert prev_res.status_code == 200
            assert secret_note not in prev_res.text
            assert prev_res.json()["document"]["grand_total"] == "29500.00"

            # Download PDF and inspect with PyMuPDF
            pdf_res = api_client.get(
                f"/api/v1/quotations/{quote_id}/documents/pdf",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert pdf_res.status_code == 200
            assert pdf_res.content.startswith(b"%PDF-")
            pdf_doc = pymupdf.open(stream=pdf_res.content, filetype="pdf")
            pdf_text = "\n".join(p.get_text("text") for p in pdf_doc)
            assert quote_num in pdf_text
            assert "29,500.00" in pdf_text
            assert secret_note not in pdf_text

            # Download DOCX and inspect with python-docx
            docx_res = api_client.get(
                f"/api/v1/quotations/{quote_id}/documents/docx",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert docx_res.status_code == 200
            opened_docx = DocxDocument(BytesIO(docx_res.content))
            docx_text = "\n".join(
                [p.text for p in opened_docx.paragraphs]
                + [c.text for t in opened_docx.tables for r in t.rows for c in r.cells]
            )
            assert quote_num in docx_text
            assert "29,500.00" in docx_text
            assert secret_note not in docx_text

            # Cross-tenant isolation: User B rejected from Co A templates, preview, PDF & DOCX
            assert (
                api_client.get(
                    f"/api/v1/quotations/{quote_id}/documents/pdf",
                    headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a},
                ).status_code
                == 403
            )
            assert (
                api_client.get(
                    f"/api/v1/quotations/{quote_id}/documents/pdf",
                    headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_b},
                ).status_code
                == 404
            )
            assert (
                api_client.get(
                    f"/api/v1/quotations/{quote_id}/documents/docx",
                    headers={"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a},
                ).status_code
                == 403
            )

            # Direct PostgREST cannot delete quotation_document_templates or tamper protected columns
            del_probe = http.delete(
                f"{settings.normalized_supabase_url}/rest/v1/quotation_document_templates",
                params={"id": f"eq.{modern['id']}"},
                headers=_rest_headers(settings, token_a),
            )
            assert del_probe.status_code in {401, 403}

            tamper_probe = http.patch(
                f"{settings.normalized_supabase_url}/rest/v1/quotation_document_templates",
                params={"id": f"eq.{modern['id']}"},
                headers=_rest_headers(settings, token_a),
                json={"template_version": 999},
            )
            assert tamper_probe.status_code in {401, 403}

            # Cross-tenant private Storage upload/signed-url rejection for letterhead & signature paths
            for folder in ("letterhead", "signature"):
                upload_probe = http.post(
                    f"{settings.normalized_supabase_url}/storage/v1/object/company-assets/{comp_a}/{folder}/unauth.png",
                    headers={
                        **_rest_headers(settings, token_b),
                        "Content-Type": "image/png",
                    },
                    content=b"\x89PNG\r\n\x1a\n",
                )
                assert upload_probe.status_code in {400, 401, 403}

            # Owner can create/customize template and switch default cleanly (restoring classic afterward)
            set_def_res = api_client.post(
                f"/api/v1/quotation-templates/{modern['id']}/set-default",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert set_def_res.status_code == 200
            assert set_def_res.json()["is_default"] is True
            restore_def = api_client.post(
                f"/api/v1/quotation-templates/{classic['id']}/set-default",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
            assert restore_def.status_code == 200

            # Archive test quotation to leave clean state
            _ = user_a
            api_client.post(
                f"/api/v1/quotations/{quote_id}/archive",
                headers={"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a},
            )
