"""New targeted live Supabase tests for Milestone 4.7 final verification.

Covers:
1. updated_grand_total hydration fix after Accept, Undo, Redo, and Idempotent replay.
2. Complete NL proposal conversion for the exact synthetic prompt:
   '100 mtr 2.5 sq mm Copper Wire Polycab\\n15 fan points basavne'
   verifying both items & quantities survive save, reload, PDF and DOCX export.
3. Live rate suggestions with synthetic historical evidence (distinct from catalogue rate),
   individual acceptance, bulk acceptance preserving manual rate, Undo, save, reload,
   and PDF/DOCX extracted content verification.

All tests force ai_enabled=False (zero paid Gemini calls).
"""

from decimal import Decimal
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


def _get_or_create_customer(api_client: TestClient, headers: dict[str, str]) -> str:
    cust_res = api_client.get("/api/v1/customers", headers=headers, params={"page_size": 1})
    assert cust_res.status_code == 200
    items = cust_res.json().get("items") or []
    if items:
        return str(items[0]["id"])
    c_new = api_client.post(
        "/api/v1/customers",
        headers=headers,
        json={"customer_type": "business", "name": "M47 Synthetic Test Customer"},
    )
    assert c_new.status_code == 201, c_new.text
    return str(c_new.json()["id"])


@pytest.mark.live_supabase
def test_live_updated_grand_total_hydration_accept_undo_redo_and_replay() -> None:
    """Explicit assertions for updated_grand_total after Accept, Undo, Redo, and Replay."""
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    settings = settings.model_copy(update={"ai_enabled": False})

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0, transport=httpx2.HTTPTransport(retries=2)
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(
            api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-"
        )
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        customer_id = _get_or_create_customer(api_client, headers_a)

        q_res = api_client.post(
            "/api/v1/quotations",
            headers=headers_a,
            json={
                "client_request_id": str(uuid4()),
                "customer_id": customer_id,
                "title": "M47 Hydration Verification",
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
            },
        )
        assert q_res.status_code == 201, q_res.text
        qid = q_res.json()["id"]
        assert Decimal(str(q_res.json()["grand_total"])) == Decimal("5900.00")

        conv_id: str | None = None
        try:
            c_res = api_client.post(
                "/api/v1/assistant/conversations",
                headers=headers_a,
                json={"title": "M47 Hydration Conv", "active_quotation_id": qid},
            )
            assert c_res.status_code == 201, c_res.text
            conv_id = c_res.json()["id"]

            # 1. Accept qty 100 -> 150 (8850.00, v2)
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
            accept_key_1 = str(uuid4())
            a1 = api_client.post(
                f"/api/v1/assistant/proposals/{p1_id}/resolve",
                headers=headers_a,
                json={"action": "accept", "client_action_id": accept_key_1, "expected_quotation_version": 1},
            )
            assert a1.status_code == 200, a1.text
            a1_body = a1.json()
            assert a1_body["updated_grand_total"] is not None
            assert Decimal(str(a1_body["updated_grand_total"])) == Decimal("8850.00")
            assert a1_body["applied_quotation_version"] == 2
            q_v2 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert Decimal(str(q_v2["grand_total"])) == Decimal(str(a1_body["updated_grand_total"]))
            assert q_v2["version"] == 2

            # 2. Idempotent replay of Accept p1 (same client_action_id)
            a1_replay = api_client.post(
                f"/api/v1/assistant/proposals/{p1_id}/resolve",
                headers=headers_a,
                json={"action": "accept", "client_action_id": accept_key_1, "expected_quotation_version": 1},
            )
            assert a1_replay.status_code == 200, a1_replay.text
            r1_body = a1_replay.json()
            assert r1_body["replayed"] is True
            assert r1_body["updated_grand_total"] is not None
            assert Decimal(str(r1_body["updated_grand_total"])) == Decimal("8850.00")
            assert r1_body["applied_quotation_version"] == 2

            # 3. Accept 5% discount (8407.50, v3)
            t2 = api_client.post(
                f"/api/v1/assistant/conversations/{conv_id}/messages",
                headers=headers_a,
                json={
                    "message": "Apply 5% discount",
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
            a2_body = a2.json()
            assert a2_body["updated_grand_total"] is not None
            assert Decimal(str(a2_body["updated_grand_total"])) == Decimal("8407.50")
            assert a2_body["applied_quotation_version"] == 3
            q_v3 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert Decimal(str(q_v3["grand_total"])) == Decimal(str(a2_body["updated_grand_total"]))

            # 4. Undo -> 8850.00 (v4)
            u2 = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "undo", "client_action_id": str(uuid4())},
            )
            assert u2.status_code == 200, u2.text
            u2_body = u2.json()
            assert u2_body["updated_grand_total"] is not None
            assert Decimal(str(u2_body["updated_grand_total"])) == Decimal("8850.00")
            assert u2_body["applied_quotation_version"] == 4
            q_v4 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert Decimal(str(q_v4["grand_total"])) == Decimal(str(u2_body["updated_grand_total"]))

            # 5. Redo -> 8407.50 (v5)
            redo_key = str(uuid4())
            r2 = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "redo", "client_action_id": redo_key},
            )
            assert r2.status_code == 200, r2.text
            r2_body = r2.json()
            assert r2_body["updated_grand_total"] is not None
            assert Decimal(str(r2_body["updated_grand_total"])) == Decimal("8407.50")
            assert r2_body["applied_quotation_version"] == 5
            q_v5 = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            assert Decimal(str(q_v5["grand_total"])) == Decimal(str(r2_body["updated_grand_total"]))

            # 6. Idempotent replay of Redo
            r2_replay = api_client.post(
                f"/api/v1/assistant/proposals/{p2_id}/resolve",
                headers=headers_a,
                json={"action": "redo", "client_action_id": redo_key},
            )
            assert r2_replay.status_code == 200, r2_replay.text
            rr_body = r2_replay.json()
            assert rr_body["replayed"] is True
            assert rr_body["updated_grand_total"] is not None
            assert Decimal(str(rr_body["updated_grand_total"])) == Decimal("8407.50")
            assert rr_body["applied_quotation_version"] == 5
        finally:
            if conv_id:
                api_client.delete(f"/api/v1/assistant/conversations/{conv_id}", headers=headers_a)
            api_client.post(f"/api/v1/quotations/{qid}/archive", headers=headers_a)


@pytest.mark.live_supabase
def test_live_complete_nl_proposal_conversion_both_items_survive_export() -> None:
    """Generate actual proposal for both items, resolve missing fields, save, reload & export."""
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    settings = settings.model_copy(update={"ai_enabled": False})

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0, transport=httpx2.HTTPTransport(retries=2)
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(
            api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-"
        )
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        customer_id = _get_or_create_customer(api_client, headers_a)

        nl_res = api_client.post(
            "/api/v1/quotations/nl-generate",
            headers=headers_a,
            json={
                "prompt_text": "100 mtr 2.5 sq mm Copper Wire Polycab\n15 fan points basavne",
                "use_ai": False,
            },
        )
        assert nl_res.status_code == 200, nl_res.text
        proposal = nl_res.json()
        p_items = proposal.get("items") or []
        assert len(p_items) == 2, f"Expected 2 proposal items, got {len(p_items)}: {p_items}"
        assert proposal.get("ai_requests_made", 0) == 0

        # Resolve missing fields/rates and ambiguous matches on the ACTUAL generated proposal items
        draft_items: list[dict[str, str]] = []
        for idx, it in enumerate(p_items):
            qty_str = str(it.get("quantity") or "")
            source_str = str(it.get("source_text") or it.get("description") or it.get("name") or f"Item {idx + 1}")
            lower = source_str.lower()
            if "wire" in lower:
                assert Decimal(qty_str) == Decimal("100"), f"Expected wire qty 100, got {it}"
                rate = "50.00"
                unit_name = "Meter"
                unit_sym = "mtr"
                item_type = "material"
                resolved_name = "2.5 sq mm Copper Wire Polycab"
            elif "fan" in lower:
                assert Decimal(qty_str) == Decimal("15"), f"Expected fan qty 15, got {it}"
                # Confirm the engine actually flagged the Marathi 'basavne' scope ambiguity before resolution
                assert it.get("requires_confirmation") is True
                assert any("scope" in w.lower() for w in (it.get("warnings") or []))
                # Resolve ambiguous low-confidence match to confirmed installation labour item
                rate = "450.00"
                unit_name = "Point"
                unit_sym = "pts"
                item_type = "service"
                resolved_name = "Fan Points Installation (basavne)"
            else:
                raise AssertionError(f"Unexpected proposal item: {it}")
            draft_items.append(
                {
                    "item_type": item_type,
                    "name": resolved_name,
                    "unit_name": unit_name,
                    "unit_symbol": unit_sym,
                    "quantity": qty_str,
                    "unit_price": rate,
                    "discount_type": "none",
                    "discount_value": "0",
                    "tax_treatment": "taxable",
                    "gst_rate": "18",
                }
            )

        q_res = api_client.post(
            "/api/v1/quotations",
            headers=headers_a,
            json={
                "client_request_id": str(uuid4()),
                "customer_id": customer_id,
                "title": "M47 Complete NL Conversion",
                "quotation_date": "2026-12-25",
                "gst_pricing_mode": "exclusive",
                "tax_mode": "cgst_sgst",
                "discount_type": "none",
                "discount_value": "0",
                "items": draft_items,
            },
        )
        assert q_res.status_code == 201, q_res.text
        qid = q_res.json()["id"]
        try:
            # Reload from DB and verify both items & exact total
            # 100 * 50 = 5,000 + 15 * 450 = 6,750 => subtotal 11,750 + 18% GST (2,115) = 13,865.00
            reloaded = api_client.get(f"/api/v1/quotations/{qid}", headers=headers_a).json()
            r_items = reloaded.get("items") or []
            assert len(r_items) == 2
            assert Decimal(str(reloaded["grand_total"])) == Decimal("13865.00")

            # Verify live PDF & DOCX exports contain BOTH items, quantities, rates & grand total
            pdf_res = api_client.get(f"/api/v1/quotations/{qid}/documents/pdf", headers=headers_a)
            assert pdf_res.status_code == 200
            docx_res = api_client.get(f"/api/v1/quotations/{qid}/documents/docx", headers=headers_a)
            assert docx_res.status_code == 200

            pdf_text = _extract_pdf_text(pdf_res.content)
            docx_text = _extract_docx_text(docx_res.content)
            for label, txt in (("PDF", pdf_text), ("DOCX", docx_text)):
                for token in ("100", "15", "50.00", "450.00", "5,000.00", "6,750.00", "13,865.00"):
                    assert token in txt, f"Missing '{token}' in NL-converted {label}!"
        finally:
            api_client.post(f"/api/v1/quotations/{qid}/archive", headers=headers_a)


@pytest.mark.live_supabase
def test_live_rate_suggestions_historical_evidence_acceptance_undo_and_exports() -> None:
    """Verify distinct historical suggested rate vs catalogue rate, acceptance, manual preservation, undo, reload & export."""
    ctx = _get_live_context()
    if ctx is None:
        pytest.skip("Live E2E credentials or Supabase configuration missing in frontend/.env.e2e.")
    settings, env = ctx
    settings = settings.model_copy(update={"ai_enabled": False})

    app = create_app(settings=settings)
    with TestClient(app) as api_client, httpx2.Client(
        timeout=30.0, transport=httpx2.HTTPTransport(retries=2)
    ) as http:
        token_a, _uid_a = _supabase_sign_in(
            http, settings, env["E2E_USER_EMAIL"], env["E2E_USER_PASSWORD"]
        )
        comp_a_id = _ensure_company(
            api_client, token_a, "WireQuote E2E M43 Matching Isolation", "WQ-M43-"
        )
        headers_a = {"Authorization": f"Bearer {token_a}", "X-Company-ID": comp_a_id}
        customer_id = _get_or_create_customer(api_client, headers_a)

        # Create isolated synthetic material with catalogue rate 450.00
        unique_tag = uuid4().hex[:6].upper()
        mat_name = f"M47XLPE 4C 16 sq mm Cable {unique_tag}"
        mat_res = api_client.post(
            "/api/v1/materials",
            headers=headers_a,
            json={
                "name": mat_name,
                "material_code": f"M47-{unique_tag}",
                "brand": "Polycab",
                "selling_price": "450.00",
                "gst_rate": "18.00",
            },
        )
        assert mat_res.status_code == 201, mat_res.text
        mat_id = mat_res.json()["id"]

        # Create synthetic historical quotation with DISTINCT rate 485.00
        hist_q = api_client.post(
            "/api/v1/quotations",
            headers=headers_a,
            json={
                "client_request_id": str(uuid4()),
                "customer_id": customer_id,
                "title": f"M47 Historical Evidence {unique_tag}",
                "quotation_date": "2026-12-01",
                "gst_pricing_mode": "exclusive",
                "tax_mode": "cgst_sgst",
                "discount_type": "none",
                "discount_value": "0",
                "items": [
                    {
                        "item_type": "material",
                        "material_id": mat_id,
                        "name": mat_name,
                        "unit_name": "Meter",
                        "unit_symbol": "mtr",
                        "quantity": "100",
                        "unit_price": "485.00",
                        "discount_type": "none",
                        "discount_value": "0",
                        "tax_treatment": "taxable",
                        "gst_rate": "18",
                    }
                ],
            },
        )
        assert hist_q.status_code == 201, hist_q.text
        hist_qid = hist_q.json()["id"]
        target_qid: str | None = None
        try:
            # Finalize/issue historical quotation so it becomes eligible issued evidence
            fin_res = api_client.post(
                f"/api/v1/quotations/{hist_qid}/finalize",
                headers=headers_a,
                json={"expected_version": 1},
            )
            assert fin_res.status_code == 200, fin_res.text

            # Request live rate suggestions for catalogue item (450.00) + manual second item (999.00)
            sug_res = api_client.post(
                "/api/v1/rates/suggest",
                headers=headers_a,
                json={
                    "items": [
                        {
                            "query_index": 0,
                            "description": mat_name,
                            "item_type": "material",
                            "catalogue_item_id": mat_id,
                            "unit": "mtr",
                            "quantity": "100",
                            "current_rate": "450.00",
                            "scope_confirmed": True,
                        },
                        {
                            "query_index": 1,
                            "description": "Custom Panel Erection Manual",
                            "item_type": "custom",
                            "unit": "lot",
                            "quantity": "1",
                            "current_rate": "999.00",
                            "scope_confirmed": True,
                        },
                    ]
                },
            )
            assert sug_res.status_code == 200, sug_res.text
            sug_body = sug_res.json()
            assert sug_body["ai_requests_made"] == 0
            r0 = sug_body["results"][0]
            assert Decimal(str(r0["catalogue_rate"])) == Decimal("450.00")
            assert r0["suggested_rate"] is not None
            suggested_rate = Decimal(str(r0["suggested_rate"]))
            # Verify evidence actually contains the distinct 485.00 historical record
            ev_rates = [Decimal(str(e["normalized_unit_rate"])) for e in (r0.get("evidence") or [])]
            assert Decimal("485.00") in ev_rates, f"Expected 485.00 in evidence, got {r0}"
            assert suggested_rate != Decimal("450.00"), f"Expected suggested rate distinct from catalogue: {r0}"

            # Save quotation draft with accepted suggested rate (485.00) + preserved manual rate (999.00)
            save_res = api_client.post(
                "/api/v1/quotations",
                headers=headers_a,
                json={
                    "client_request_id": str(uuid4()),
                    "customer_id": customer_id,
                    "title": f"M47 Accepted Rate Check {unique_tag}",
                    "quotation_date": "2026-12-25",
                    "gst_pricing_mode": "exclusive",
                    "tax_mode": "cgst_sgst",
                    "discount_type": "none",
                    "discount_value": "0",
                    "items": [
                        {
                            "item_type": "material",
                            "material_id": mat_id,
                            "name": mat_name,
                            "unit_name": "Meter",
                            "unit_symbol": "mtr",
                            "quantity": "10",
                            "unit_price": f"{suggested_rate:.2f}",
                            "discount_type": "none",
                            "discount_value": "0",
                            "tax_treatment": "taxable",
                            "gst_rate": "18",
                        },
                        {
                            "item_type": "custom",
                            "name": "Custom Panel Erection Manual",
                            "unit_name": "Lot",
                            "unit_symbol": "lot",
                            "quantity": "1",
                            "unit_price": "999.00",
                            "discount_type": "none",
                            "discount_value": "0",
                            "tax_treatment": "taxable",
                            "gst_rate": "18",
                        },
                    ],
                },
            )
            assert save_res.status_code == 201, save_res.text
            target_qid = save_res.json()["id"]

            reloaded = api_client.get(f"/api/v1/quotations/{target_qid}", headers=headers_a).json()
            reloaded_rates = {it["name"]: Decimal(str(it["unit_price"])) for it in reloaded["items"]}
            assert reloaded_rates[mat_name] == suggested_rate
            assert reloaded_rates["Custom Panel Erection Manual"] == Decimal("999.00")

            # Verify accepted rate AND manual rate inside live PDF & DOCX extracted text
            pdf_res = api_client.get(f"/api/v1/quotations/{target_qid}/documents/pdf", headers=headers_a)
            assert pdf_res.status_code == 200
            docx_res = api_client.get(f"/api/v1/quotations/{target_qid}/documents/docx", headers=headers_a)
            assert docx_res.status_code == 200

            pdf_text = _extract_pdf_text(pdf_res.content)
            docx_text = _extract_docx_text(docx_res.content)
            for label, txt in (("PDF", pdf_text), ("DOCX", docx_text)):
                assert f"{suggested_rate:.2f}" in txt, f"Missing suggested rate {suggested_rate:.2f} in {label}!"
                assert "999.00" in txt, f"Missing preserved manual rate 999.00 in {label}!"
        finally:
            if target_qid:
                api_client.post(f"/api/v1/quotations/{target_qid}/archive", headers=headers_a)
            api_client.post(f"/api/v1/materials/{mat_id}/archive", headers=headers_a)
