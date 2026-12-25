"""Complete live Supabase integrated contractor workflow test (M4.1 -> M4.7, Gemini disabled)."""

from io import BytesIO
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
import httpx2
from pypdf import PdfReader
import pytest

from app.main import create_app
from tests.test_quotations_live import (
    _ensure_company,
    _get_live_context,
    _supabase_sign_in,
)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx_text(docx_bytes: bytes) -> str:
    doc = Document(BytesIO(docx_bytes))
    parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


@pytest.mark.live_supabase
def test_complete_live_contractor_workflow_with_pdf_docx_content_verification() -> None:
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    # Force Gemini OFF for this integrated live verification (zero paid AI calls!)
    settings = settings.model_copy(update={"ai_enabled": False})

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0,
        transport=httpx2.HTTPTransport(retries=2),
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        token_b, _uid_b = _supabase_sign_in(
            http, settings, env["E2E_SECOND_USER_EMAIL"], env["E2E_SECOND_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(
            api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-"
        )
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        headers_b = {"Authorization": f"Bearer {token_b}", "X-Company-ID": comp_a_id}

        # 1. Customer selection / creation
        cust_res = api_client.get("/api/v1/customers", headers=headers_a, params={"page_size": 1})
        assert cust_res.status_code == 200
        items = cust_res.json().get("items") or []
        if items:
            customer_id = items[0]["id"]
        else:
            c_new = api_client.post(
                "/api/v1/customers",
                headers=headers_a,
                json={"customer_type": "business", "name": "M47 Live Synthetic Customer"},
            )
            assert c_new.status_code == 201
            customer_id = c_new.json()["id"]

        # 2. Natural language quotation generation (Gemini OFF -> deterministic fallback)
        nl_res = api_client.post(
            "/api/v1/quotations/nl-generate",
            headers=headers_a,
            json={
                "prompt_text": "100 mtr 2.5 sq mm Copper Wire Polycab\n15 fan points basavne",
                "use_ai": False,
            },
        )
        assert nl_res.status_code == 200, nl_res.text
        nl_data = nl_res.json()
        assert len(nl_data.get("items") or []) >= 2
        assert nl_data.get("ai_requests_made", 0) == 0

        # 3. Rate suggestions (zero AI calls)
        rate_res = api_client.post(
            "/api/v1/rates/suggest",
            headers=headers_a,
            json={"items": [{"description": "2.5 sq mm Copper Wire Polycab", "quantity": "100"}]},
        )
        assert rate_res.status_code == 200, rate_res.text
        assert rate_res.json().get("ai_requests_made", 0) == 0

        # 4. Save draft quotation (100 mtr x 50.00 + 18% GST = 5,900.00) with idempotency key
        req_id = str(uuid4())
        q_payload = {
            "client_request_id": req_id,
            "customer_id": customer_id,
            "title": "M47 Integrated Live Workflow",
            "quotation_date": "2026-12-25",
            "gst_pricing_mode": "exclusive",
            "tax_mode": "cgst_sgst",
            "discount_type": "none",
            "discount_value": "0",
            "items": [
                {
                    "item_type": "custom",
                    "name": "2.5 sq mm Copper Wire",
                    "unit_name": "Meter",
                    "unit_symbol": "mtr",
                    "quantity": "100",
                    "unit_price": "50.00",
                    "discount_type": "none",
                    "discount_value": "0",
                    "tax_treatment": "taxable",
                    "gst_rate": "18",
                }
            ],
        }
        q_res = api_client.post("/api/v1/quotations", headers=headers_a, json=q_payload)
        assert q_res.status_code == 201, q_res.text
        qid = q_res.json()["id"]
        assert float(q_res.json()["grand_total"]) == 5900.00

        conv_id: str | None = None
        try:
            # 5. Open assistant conversation linked to saved draft
            c_res = api_client.post(
                "/api/v1/assistant/conversations",
                headers=headers_a,
                json={"title": "M47 Integrated Live", "active_quotation_id": qid},
            )
            assert c_res.status_code == 201, c_res.text
            conv_id = c_res.json()["id"]

            # 6. Quantity change: 100 -> 150 mtr (7,500 + 1,350 = 8,850.00)
            t1 = api_client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=headers_a,
                json={
                    "message": "Change quantity of copper wire to 150",
                    "active_quotation_id": qid,
                    "client_message_id": str(uuid4()),
                },
            )
            assert t1.status_code == 200, t1.text
            p1_id = t1.json()["proposal"]["id"]
            a1 = api_client.post(
                f"/api/v1/assistant/proposals/{p1_id}/resolve",
                headers=headers_a,
                json={"action": "accept", "client_action_id": str(uuid4()), "expected_quotation_version": 1},
            )
            assert a1.status_code == 200, a1.text
            q_v2 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert float(q_v2["grand_total"]) == 8850.00, f"a1={a1.json()} q_v2={q_v2.get('grand_total')}"

            # 7. Apply 5% pre-GST discount (7,500 - 375 = 7,125 + 1,282.50 = 8,407.50)
            t2 = api_client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=headers_a,
                json={
                    "message": "Is quotation mein 5 percent discount lagao",
                    "active_quotation_id": qid,
                    "client_message_id": str(uuid4()),
                },
            )
            assert t2.status_code == 200, t2.text
            p2_id = t2.json()["proposal"]["id"]
            a2 = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "accept", "client_action_id": str(uuid4()), "expected_quotation_version": 2},
            )
            assert a2.status_code == 200, a2.text
            q_v3 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert float(q_v3["grand_total"]) == 8407.50

            # 8. Undo -> 8,850.00, Redo -> 8,407.50
            u2 = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "undo", "client_action_id": str(uuid4())},
            )
            assert u2.status_code == 200, u2.text
            q_v4 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert float(q_v4["grand_total"]) == 8850.00

            r2 = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "redo", "client_action_id": str(uuid4())},
            )
            assert r2.status_code == 200, r2.text
            q_v5 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert float(q_v5["grand_total"]) == 8407.50

            # 9. Verify actual extracted PDF & DOCX financial text from live server!
            pdf_res = api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=headers_a)
            assert pdf_res.status_code == 200
            docx_res = api_client.get(f"/api/v1/quotations/{qid}/documents/docx", headers=headers_a)
            assert docx_res.status_code == 200

            pdf_text = _extract_pdf_text(pdf_res.content)
            docx_text = _extract_docx_text(docx_res.content)
            for label, txt in (("PDF", pdf_text), ("DOCX", docx_text)):
                for token in ("7,500.00", "375.00", "7,125.00", "641.25", "8,407.50"):
                    assert token in txt, f"Missing '{token}' in live exported {label}!"

            # 10. Cross-company isolation verified live
            assert api_client.get(f"/api/v1/quotations/{qid}", headers=headers_b).status_code == 403
            assert api_client.get(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_b).status_code == 403
            assert api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=headers_b).status_code == 403
        finally:
            if conv_id:
                api_client.delete(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_a)
            api_client.post(f"/api/v1/quotations/{qid}/archive", headers=headers_a)
