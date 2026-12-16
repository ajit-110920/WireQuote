"""Offline integration tests for Milestone 3.5 document templates, preview, PDF & DOCX generation."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
import threading
import time
from typing import Any
from uuid import UUID, uuid4
import zipfile

from docx import Document as DocxDocument
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from PIL import Image
import pymupdf

from app.core.config import Settings
from app.core.security import AuthenticatedUser, get_current_user
from app.main import create_app
from app.services.quotation_document_data import (
    safe_document_filename,
    validate_and_normalize_branding_image,
)
from app.services.supabase_rest import get_supabase_rest_client

USER_OWNER = UUID("11111111-1111-1111-1111-111111111111")
USER_ESTIMATOR = UUID("22222222-2222-2222-2222-222222222222")
USER_VIEWER = UUID("33333333-3333-3333-3333-333333333333")
USER_OUTSIDER = UUID("44444444-4444-4444-4444-444444444444")

COMPANY_A = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMPANY_B = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

QUOTE_A = UUID("77777777-0000-0000-0000-000000000001")
QUOTE_A_LARGE = UUID("77777777-0000-0000-0000-000000000002")
QUOTE_B = UUID("77777777-0000-0000-0000-000000000099")


def _png_bytes(color: tuple[int, int, int] = (30, 41, 59), size: tuple[int, int] = (120, 48)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="PNG")
    return buf.getvalue()


class FakeDocumentStore:
    """Thread-safe in-memory store modeling companies, templates, quotations & private storage."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        now = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc).isoformat()
        self.memberships: dict[tuple[UUID, UUID], str] = {
            (COMPANY_A, USER_OWNER): "owner",
            (COMPANY_A, USER_ESTIMATOR): "estimator",
            (COMPANY_A, USER_VIEWER): "viewer",
            (COMPANY_B, USER_OUTSIDER): "owner",
        }
        self.companies: dict[UUID, dict[str, Any]] = {
            COMPANY_A: {
                "id": str(COMPANY_A),
                "name": "Apex Electricals Pvt Ltd",
                "email": "quotes@apex.example.com",
                "phone": "+91-20-5555-0100",
                "address": "Plot 18, MIDC Bhosari, Pune 411026",
                "website": "https://apex.example.com",
                "tax_id": "27AABCA1234E1Z5",
                "currency_code": "INR",
                "default_tax_rate": 18.0,
                "quote_prefix": "WQ-",
                "terms_and_conditions": "100% tested before dispatch.",
                "logo_path": f"{COMPANY_A}/logo/logo-1.png",
            },
            COMPANY_B: {
                "id": str(COMPANY_B),
                "name": "Bolt Infra Systems",
                "email": "sales@bolt.example.com",
                "phone": "+91-80-5555-0200",
                "address": "Electronic City, Bengaluru 560100",
                "website": None,
                "tax_id": "29AABCB9876F1Z2",
                "currency_code": "INR",
                "default_tax_rate": 18.0,
                "quote_prefix": "BC-",
                "terms_and_conditions": "Bolt standard terms.",
                "logo_path": None,
            },
        }
        self.storage_objects: dict[str, bytes] = {
            f"{COMPANY_A}/logo/logo-1.png": _png_bytes((180, 83, 9), (140, 60)),
            f"{COMPANY_A}/signature/sig-1.png": _png_bytes((15, 23, 42), (160, 50)),
        }
        self.templates: dict[UUID, dict[str, Any]] = {}
        self._seed_company(COMPANY_A, now)
        self._seed_company(COMPANY_B, now)

        self.quotations: dict[UUID, dict[str, Any]] = {
            QUOTE_A: self._make_sample_quote(
                quote_id=QUOTE_A,
                company_id=COMPANY_A,
                quote_number="WQ-26-27-0001",
                title="Main LT Switchboard & Earthing <415V & Test>",
                item_count=3,
                secret_internal_note="SECRET_MARGIN_DO_NOT_LEAK_19_PERCENT",
                now=now,
            ),
            QUOTE_A_LARGE: self._make_sample_quote(
                quote_id=QUOTE_A_LARGE,
                company_id=COMPANY_A,
                quote_number="WQ-26-27-0002",
                title="55-Item Multi-Page Tower Electrical Schedule",
                item_count=55,
                secret_internal_note="SECRET_LARGE_QUOTE_INTERNAL_NOTE",
                now=now,
            ),
            QUOTE_B: self._make_sample_quote(
                quote_id=QUOTE_B,
                company_id=COMPANY_B,
                quote_number="BC-26-27-0001",
                title="Bolt Tenant Isolated Quote",
                item_count=2,
                secret_internal_note="SECRET_BOLT_NOTE",
                now=now,
            ),
        }

    def _seed_company(self, company_id: UUID, now: str) -> None:
        defs = [
            ("Classic Contractor", "classic_contractor", True, "QUOTATION", "#1E293B", "#B45309"),
            ("Modern Professional", "modern_professional", False, "COMMERCIAL QUOTATION", "#0F172A", "#0284C7"),
            ("Detailed BOQ", "detailed_boq", False, "BILL OF QUANTITIES & QUOTATION", "#1E293B", "#047857"),
        ]
        for name, layout_key, is_def, title, primary, accent in defs:
            tid = uuid4()
            self.templates[tid] = {
                "id": str(tid),
                "company_id": str(company_id),
                "name": name,
                "layout_key": layout_key,
                "description": f"{name} layout",
                "is_default": is_def,
                "is_active": True,
                "template_version": 1,
                "document_title": title,
                "paper_size": "A4",
                "primary_color": primary,
                "accent_color": accent,
                "margin_top_mm": Decimal("16.0"),
                "margin_bottom_mm": Decimal("16.0"),
                "margin_left_mm": Decimal("14.0"),
                "margin_right_mm": Decimal("14.0"),
                "use_company_logo": True,
                "letterhead_path": None,
                "signature_path": f"{company_id}/signature/sig-1.png" if company_id == COMPANY_A and is_def else None,
                "header_text": "Class-I Licensed Electrical Engineers",
                "footer_text": "Registered Office: Pune MIDC",
                "signatory_label": "Authorized Signatory",
                "signatory_name": "A. Engineer",
                "show_customer_signature": layout_key == "classic_contractor",
                "customer_signatory_label": (
                    "Customer Signature" if layout_key == "classic_contractor" else "Customer Acceptance / Signature"
                ),
                "show_company_address": True,
                "show_company_gstin": True,
                "show_company_contact": True,
                "show_hsn_sac": layout_key != "classic_contractor",
                "show_item_code": layout_key != "classic_contractor",
                "show_item_description": True,
                "show_discount_column": layout_key != "classic_contractor",
                "show_gst_column": layout_key != "classic_contractor",
                "show_gst_breakup": True,
                "show_amount_in_words": True,
                "show_payment_terms": True,
                "show_terms_and_conditions": True,
                "show_customer_notes": True,
                "show_signature_block": True,
                "show_page_numbers": True,
                "show_draft_watermark": True,
                "default_payment_terms": "50% advance with PO",
                "default_terms_and_conditions": None,
                "default_customer_notes": None,
                "created_by": str(USER_OWNER),
                "updated_by": str(USER_OWNER),
                "created_at": now,
                "updated_at": now,
            }

    @staticmethod
    def _make_sample_quote(
        *,
        quote_id: UUID,
        company_id: UUID,
        quote_number: str,
        title: str,
        item_count: int,
        secret_internal_note: str,
        now: str,
    ) -> dict[str, Any]:
        sec_id = str(uuid4())
        items: list[dict[str, Any]] = []
        taxable_sum = Decimal("0.00")
        tax_sum = Decimal("0.00")
        for idx in range(1, item_count + 1):
            qty = Decimal("2.000")
            price = Decimal("1000.00")
            gross = Decimal("2000.00")
            tax = Decimal("360.00")
            tot = Decimal("2360.00")
            taxable_sum += gross
            tax_sum += tax
            items.append({
                "id": str(uuid4()),
                "company_id": str(company_id),
                "quotation_id": str(quote_id),
                "section_id": sec_id,
                "item_type": "material",
                "material_id": None,
                "service_id": None,
                "item_code": f"EL-{idx:03d}",
                "name": f"Copper Feeder Assembly #{idx} <script>alert(1)</script> & Test",
                "description": f"Armoured 4-core supply batch #{idx} for switchgear bay",
                "hsn_sac_code": "85444999",
                "unit_name": "Meter",
                "unit_symbol": "m",
                "quantity": str(qty),
                "unit_price": str(price),
                "discount_type": "none",
                "discount_value": "0.00",
                "tax_treatment": "taxable",
                "gst_rate": "18.00",
                "line_gross": str(gross),
                "line_item_discount": "0.00",
                "line_net_amount": str(gross),
                "line_quote_discount": "0.00",
                "line_taxable_amount": str(gross),
                "line_tax_amount": str(tax),
                "line_total": str(tot),
                "sort_order": idx - 1,
                # Even if an attacker ever poked extra fields in mock storage, exporter strips them
                "purchase_price": "SECRET_COST_555",
                "cost_price": "SECRET_LABOUR_444",
            })

        half_tax = (tax_sum / Decimal("2")).quantize(Decimal("0.01"))
        grand = taxable_sum + tax_sum
        return {
            "id": str(quote_id),
            "company_id": str(company_id),
            "customer_id": str(uuid4()),
            "quotation_number": quote_number,
            "financial_year": "26-27",
            "sequence_number": 1,
            "status": "draft",
            "version": 1,
            "revision_number": 1,
            "template_id": None,
            "source_type": "manual",
            "title": title,
            "project_name": "Industrial Distribution Upgrade",
            "reference_number": "RFQ-2026-09",
            "quotation_date": "2026-12-14",
            "validity_date": "2027-01-13",
            "currency_code": "INR",
            "customer_type_snapshot": "business",
            "customer_name_snapshot": "R. Mehta",
            "customer_business_name_snapshot": "Metro Infra Pvt Ltd",
            "customer_contact_person_snapshot": "R. Mehta",
            "customer_email_snapshot": "mehta@metro.example.com",
            "customer_phone_snapshot": "+919822011111",
            "customer_billing_address_snapshot": "Tower 4, MIDC",
            "customer_site_address_snapshot": "Plant Site B",
            "customer_city_snapshot": "Pune",
            "customer_state_snapshot": "Maharashtra",
            "customer_postal_code_snapshot": "411026",
            "customer_country_snapshot": "India",
            "customer_tax_id_snapshot": "27AABCM1234E1Z1",
            "company_state": "Maharashtra",
            "place_of_supply_state": "Maharashtra",
            "gst_pricing_mode": "exclusive",
            "tax_mode": "auto",
            "resolved_tax_supply": "cgst_sgst",
            "discount_type": "none",
            "discount_value": "0.00",
            "gross_subtotal": str(taxable_sum),
            "item_discount_total": "0.00",
            "net_before_quote_discount": str(taxable_sum),
            "quote_discount_amount": "0.00",
            "taxable_amount": str(taxable_sum),
            "tax_amount": str(tax_sum),
            "cgst_amount": str(half_tax),
            "sgst_amount": str(half_tax),
            "igst_amount": "0.00",
            "grand_total": str(grand),
            "payment_terms": "30% advance; 70% against delivery.",
            "terms_and_conditions": "1. Valid for 30 days.\n2. Statutory GST extra as applicable.",
            "customer_notes": "Conduit routes inspected on site.",
            "internal_notes": secret_internal_note,
            "is_active": True,
            "created_by": str(USER_OWNER),
            "updated_by": str(USER_OWNER),
            "created_at": now,
            "updated_at": now,
            "sections": [
                {
                    "id": sec_id,
                    "company_id": str(company_id),
                    "quotation_id": str(quote_id),
                    "title": "Section A — Power Cabling",
                    "description": "Main & sub-main distribution",
                    "sort_order": 0,
                }
            ],
            "items": items,
        }


class FakeDocSupabaseClient:
    def __init__(self, store: FakeDocumentStore) -> None:
        self.store = store

    async def get_membership(self, company_id: UUID, user_id: UUID, access_token: str) -> dict[str, Any] | None:  # noqa: ARG002
        role = self.store.memberships.get((company_id, user_id))
        if not role:
            return None
        return {"id": str(uuid4()), "company_id": str(company_id), "user_id": str(user_id), "role": role, "is_active": True}

    async def get_company(self, company_id: UUID, access_token: str) -> dict[str, Any] | None:  # noqa: ARG002
        return self.store.companies.get(company_id)

    async def get_quotation_detail(
        self,
        company_id: UUID,
        quotation_id: UUID,
        access_token: str,  # noqa: ARG002
        *,
        include_internal_notes: bool = False,
    ) -> dict[str, Any] | None:
        q = self.store.quotations.get(quotation_id)
        if not q or q["company_id"] != str(company_id):
            return None
        copy_q = dict(q)
        if not include_internal_notes:
            copy_q.pop("internal_notes", None)
        return copy_q

    async def download_storage_object(
        self,
        object_path: str,
        access_token: str,  # noqa: ARG002
        *,
        bucket: str = "company-assets",  # noqa: ARG002
        max_bytes: int = 2 * 1024 * 1024,  # noqa: ARG002
    ) -> bytes | None:
        return self.store.storage_objects.get(object_path)

    async def list_quotation_document_templates(
        self,
        company_id: UUID,
        access_token: str,  # noqa: ARG002
        *,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        with self.store.lock:
            rows = [
                dict(t)
                for t in self.store.templates.values()
                if t["company_id"] == str(company_id)
                and (include_archived or t["is_active"])
            ]
        return sorted(rows, key=lambda r: (not r["is_active"], not r["is_default"], r["name"]))

    async def get_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any] | None:
        row = self.store.templates.get(template_id)
        if row and row["company_id"] == str(company_id):
            return dict(row)
        return None

    async def create_quotation_document_template(
        self,
        payload: dict[str, Any],
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any]:
        tid = uuid4()
        now = datetime.now(timezone.utc).isoformat()
        row = {
            **payload,
            "id": str(tid),
            "template_version": 1,
            "created_at": now,
            "updated_at": now,
        }
        with self.store.lock:
            self.store.templates[tid] = row
        return dict(row)

    async def update_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        updates: dict[str, Any],
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any] | None:
        with self.store.lock:
            row = self.store.templates.get(template_id)
            if not row or row["company_id"] != str(company_id):
                return None
            row.update(updates)
            row["template_version"] = int(row["template_version"]) + 1
            row["updated_at"] = datetime.now(timezone.utc).isoformat()
            return dict(row)

    async def set_default_quotation_document_template(
        self,
        company_id: UUID,
        template_id: UUID,
        access_token: str,  # noqa: ARG002
    ) -> dict[str, Any]:
        with self.store.lock:
            target = self.store.templates.get(template_id)
            if not target or target["company_id"] != str(company_id) or not target["is_active"]:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found.")
            for row in self.store.templates.values():
                if row["company_id"] == str(company_id):
                    row["is_default"] = (row["id"] == str(template_id))
            return dict(target)

    async def set_quotation_document_template(
        self,
        company_id: UUID,
        quotation_id: UUID,
        template_id: UUID,
        access_token: str,  # noqa: ARG002
        *,
        expected_version: int,
    ) -> dict[str, Any] | None:
        with self.store.lock:
            tpl = self.store.templates.get(template_id)
            q = self.store.quotations.get(quotation_id)
            if not tpl or tpl["company_id"] != str(company_id) or not tpl["is_active"]:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selected template not found.")
            if not q or q["company_id"] != str(company_id):
                return None
            if int(q["version"]) != expected_version:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Quotation version conflict.")
            q["template_id"] = str(template_id)
            q["version"] = int(q["version"]) + 1
            return dict(q)


def _make_client(store: FakeDocumentStore) -> tuple[TestClient, dict[str, UUID]]:
    app = create_app(Settings())
    active_user = {"id": USER_OWNER}

    def _override_user() -> AuthenticatedUser:
        return AuthenticatedUser(
            user_id=active_user["id"],
            email="test@example.com",
            role="authenticated",
            access_token="fake-jwt",
        )

    fake_client = FakeDocSupabaseClient(store)
    app.dependency_overrides[get_current_user] = _override_user
    app.dependency_overrides[get_supabase_rest_client] = lambda: fake_client
    return TestClient(app), active_user


def test_templates_preview_pdf_docx_and_confidentiality() -> None:
    store = FakeDocumentStore()
    client, active_user = _make_client(store)

    # 1. List built-in starter templates
    res = client.get("/api/v1/quotation-templates", headers={"X-Company-ID": str(COMPANY_A)})
    assert res.status_code == 200
    templates = res.json()["items"]
    assert {t["layout_key"] for t in templates} == {"classic_contractor", "modern_professional", "detailed_boq"}

    # 2. Preview excludes internal notes & secret costs, preserves authoritative totals & amount in words
    prev = client.get(f"/api/v1/quotations/{QUOTE_A}/documents/preview", headers={"X-Company-ID": str(COMPANY_A)})
    assert prev.status_code == 200
    body = prev.json()
    assert body["has_logo"] is True
    assert body["has_signature"] is True
    assert body["document"]["grand_total"] == "7080.00"
    assert "Rupees Seven Thousand Eighty Only" == body["document"]["amount_in_words"]
    raw_json = prev.text
    assert "SECRET_MARGIN_DO_NOT_LEAK" not in raw_json
    assert "SECRET_COST_555" not in raw_json
    assert "SECRET_LABOUR_444" not in raw_json

    # 3. Generate & validate PDF across all 3 templates (PyMuPDF text, pages, totals, safety)
    for tpl in templates:
        pdf_res = client.get(
            f"/api/v1/quotations/{QUOTE_A}/documents/pdf?template_id={tpl['id']}",
            headers={"X-Company-ID": str(COMPANY_A)},
        )
        assert pdf_res.status_code == 200
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.headers["content-disposition"] == 'attachment; filename="WQ-26-27-0001.pdf"'
        assert pdf_res.content.startswith(b"%PDF-")

        pdf_doc = pymupdf.open(stream=pdf_res.content, filetype="pdf")
        full_text = "\n".join(page.get_text("text") for page in pdf_doc)
        assert "WQ-26-27-0001" in full_text
        assert "Apex Electricals Pvt Ltd" in full_text
        assert "Metro Infra Pvt Ltd" in full_text
        assert "<script>alert(1)</script>" in full_text  # Safely escaped as literal text, no XML crash
        assert "7,080.00" in full_text
        assert "Rupees Seven Thousand Eighty Only" in full_text
        assert "Commercial Quotation and not a Tax Invoice" in full_text
        assert "SECRET_MARGIN_DO_NOT_LEAK" not in full_text
        assert "SECRET_COST_555" not in full_text

    # 4. Generate & inspect editable DOCX
    docx_res = client.get(f"/api/v1/quotations/{QUOTE_A}/documents/docx", headers={"X-Company-ID": str(COMPANY_A)})
    assert docx_res.status_code == 200
    assert docx_res.headers["content-disposition"] == 'attachment; filename="WQ-26-27-0001.docx"'
    with zipfile.ZipFile(BytesIO(docx_res.content)) as zf:
        media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media_files) >= 1  # Logo / signature embedded cleanly
    doc = DocxDocument(BytesIO(docx_res.content))
    docx_text = "\n".join(
        [p.text for p in doc.paragraphs]
        + [cell.text for tbl in doc.tables for row in tbl.rows for cell in row.cells]
    )
    assert "Apex Electricals Pvt Ltd" in docx_text
    assert "7,080.00" in docx_text
    assert "Rupees Seven Thousand Eighty Only" in docx_text
    assert "SECRET_MARGIN_DO_NOT_LEAK" not in docx_text
    assert "SECRET_COST_555" not in docx_text

    # 5. Large 55-item multi-page PDF check & timing budget
    t0 = time.perf_counter()
    large_pdf = client.get(f"/api/v1/quotations/{QUOTE_A_LARGE}/documents/pdf", headers={"X-Company-ID": str(COMPANY_A)})
    elapsed = time.perf_counter() - t0
    assert large_pdf.status_code == 200
    assert elapsed < 10.0
    large_doc = pymupdf.open(stream=large_pdf.content, filetype="pdf")
    assert len(large_doc) >= 4
    # Verify repeated table header exists on Page 2 (Classic Contractor default uses 'Particulars')
    page2_text = large_doc[1].get_text("text")
    assert "Particulars" in page2_text

    # 6. RBAC checks: Estimator can assign quote template (must supply expected_version), cannot mutate company templates; Viewer is read-only
    active_user["id"] = USER_ESTIMATOR
    modern_id = next(t["id"] for t in templates if t["layout_key"] == "modern_professional")
    assert client.post(
        f"/api/v1/quotations/{QUOTE_A}/template",
        json={"template_id": modern_id},
        headers={"X-Company-ID": str(COMPANY_A)},
    ).status_code == 422
    assert client.post(
        f"/api/v1/quotations/{QUOTE_A}/template",
        json={"template_id": modern_id, "expected_version": None},
        headers={"X-Company-ID": str(COMPANY_A)},
    ).status_code == 422
    assert client.post(
        f"/api/v1/quotations/{QUOTE_A}/template",
        json={"template_id": modern_id, "expected_version": 1},
        headers={"X-Company-ID": str(COMPANY_A)},
    ).status_code == 200
    assert client.patch(
        f"/api/v1/quotation-templates/{modern_id}",
        json={"document_title": "ESTIMATOR TAMPER"},
        headers={"X-Company-ID": str(COMPANY_A)},
    ).status_code == 403

    active_user["id"] = USER_VIEWER
    assert client.get(f"/api/v1/quotations/{QUOTE_A}/documents/pdf", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 200
    assert client.post(
        f"/api/v1/quotations/{QUOTE_A}/template",
        json={"template_id": modern_id, "expected_version": 2},
        headers={"X-Company-ID": str(COMPANY_A)},
    ).status_code == 403

    # 7. Cross-tenant isolation
    active_user["id"] = USER_OUTSIDER
    assert client.get(f"/api/v1/quotations/{QUOTE_A}/documents/pdf", headers={"X-Company-ID": str(COMPANY_A)}).status_code == 403
    assert client.get(f"/api/v1/quotations/{QUOTE_A}/documents/pdf", headers={"X-Company-ID": str(COMPANY_B)}).status_code == 404


def test_branding_asset_validation_and_filename_sanitization() -> None:
    assert validate_and_normalize_branding_image(b"not-an-image") is None
    assert validate_and_normalize_branding_image(b"0" * (2 * 1024 * 1024 + 5)) is None
    assert validate_and_normalize_branding_image(_png_bytes((1, 2, 3), (40, 20))) is not None

    assert safe_document_filename("../../evil\\WQ/26-27:0001\n", "pdf") == "26-27-0001.pdf"
    assert safe_document_filename("WQ-26-27-0009", "docx") == "WQ-26-27-0009.docx"


def test_cross_company_asset_path_and_concurrent_renders() -> None:
    store = FakeDocumentStore()
    client, _active_user = _make_client(store)

    templates = client.get("/api/v1/quotation-templates", headers={"X-Company-ID": str(COMPANY_A)}).json()["items"]
    tpl_id = templates[0]["id"]

    # Reject Company B storage path inside Company A template
    bad_path = f"{COMPANY_B}/letterhead/stolen.png"
    bad_res = client.patch(
        f"/api/v1/quotation-templates/{tpl_id}",
        json={"letterhead_path": bad_path},
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert bad_res.status_code == 422

    # Missing company asset fails gracefully without aborting PDF generation
    store.storage_objects.pop(f"{COMPANY_A}/logo/logo-1.png", None)
    graceful = client.get(f"/api/v1/quotations/{QUOTE_A}/documents/pdf", headers={"X-Company-ID": str(COMPANY_A)})
    assert graceful.status_code == 200
    assert graceful.content.startswith(b"%PDF-")

    # Stale expected_version rejects template assignment (409), matching version succeeds & bumps version
    _active_user["id"] = USER_OWNER
    classic_id = next(t["id"] for t in templates if t["layout_key"] == "classic_contractor")
    conflict_res = client.post(
        f"/api/v1/quotations/{QUOTE_A}/template",
        json={"template_id": classic_id, "expected_version": 99},
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert conflict_res.status_code == 409

    # Compact classic contractor format + dual Customer/Proprietor signatures
    compact_patch = client.patch(
        f"/api/v1/quotation-templates/{classic_id}",
        json={
            "show_item_code": False,
            "show_hsn_sac": False,
            "show_discount_column": False,
            "show_gst_column": False,
            "show_customer_signature": True,
            "customer_signatory_label": "Customer Signature",
        },
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert compact_patch.status_code == 200

    compact_pdf = client.get(
        f"/api/v1/quotations/{QUOTE_A}/documents/pdf?template_id={classic_id}",
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert compact_pdf.status_code == 200
    compact_pdf_text = "\n".join(p.get_text("text") for p in pymupdf.open(stream=compact_pdf.content, filetype="pdf"))
    assert "Particulars" in compact_pdf_text
    assert "Customer Signature" in compact_pdf_text
    assert "HSN/SAC" not in compact_pdf_text

    compact_docx = client.get(
        f"/api/v1/quotations/{QUOTE_A}/documents/docx?template_id={classic_id}",
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert compact_docx.status_code == 200
    compact_docx_obj = DocxDocument(BytesIO(compact_docx.content))
    compact_docx_text = "\n".join(
        cell.text for tbl in compact_docx_obj.tables for row in tbl.rows for cell in row.cells
    )
    assert "Particulars" in compact_docx_text
    assert "Customer Signature" in compact_docx_text
    assert "HSN/SAC" not in compact_docx_text

    # Concurrent multi-threaded PDF + DOCX requests stay clean
    def _fetch(idx: int) -> tuple[int, bytes]:
        endpoint = "pdf" if idx % 2 == 0 else "docx"
        resp = client.get(f"/api/v1/quotations/{QUOTE_A}/documents/{endpoint}", headers={"X-Company-ID": str(COMPANY_A)})
        return resp.status_code, resp.content

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_fetch, range(8)))
    for code, payload in results:
        assert code == 200
        assert len(payload) > 1000


def test_classic_starter_compact_and_multi_section_subtotals() -> None:
    store = FakeDocumentStore()
    client, _active_user = _make_client(store)

    templates = client.get("/api/v1/quotation-templates", headers={"X-Company-ID": str(COMPANY_A)}).json()["items"]
    classic = next(t for t in templates if t["layout_key"] == "classic_contractor")
    assert classic["show_customer_signature"] is True
    assert classic["customer_signatory_label"] == "Customer Signature"
    assert classic["show_item_code"] is False
    assert classic["show_hsn_sac"] is False
    assert classic["show_discount_column"] is False
    assert classic["show_gst_column"] is False
    assert classic["show_gst_breakup"] is True

    # Verify Classic Contractor starter renders To / M/s., No. | Particulars, Amount (Excl. Tax),
    # inline GST disclosure when GST column is hidden, and Dual Signatures without HSN/SAC
    pdf_resp = client.get(
        f"/api/v1/quotations/{QUOTE_A}/documents/pdf?template_id={classic['id']}",
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert pdf_resp.status_code == 200
    pdf_txt = "\n".join(p.get_text("text") for p in pymupdf.open(stream=pdf_resp.content, filetype="pdf"))
    normalized_pdf_txt = " ".join(pdf_txt.split())
    assert "TO / M/S." in normalized_pdf_txt
    assert "M/s." in normalized_pdf_txt
    assert "Particulars" in normalized_pdf_txt
    assert "Amount (Excl. Tax)" in normalized_pdf_txt
    assert "GST: 18% extra" in normalized_pdf_txt
    assert "Customer Signature" in normalized_pdf_txt
    assert "HSN/SAC" not in normalized_pdf_txt

    # Add an item-level discount & second named section to QUOTE_A and verify non-misleading
    # Discount disclosure + pre-tax Section Subtotal in both PDF and DOCX
    q_a = store.quotations[QUOTE_A]
    q_a["items"][0]["discount_type"] = "percentage"
    q_a["items"][0]["discount_value"] = "10.00"
    q_a["items"][0]["line_item_discount"] = "200.00"
    q_a["items"][0]["line_net_amount"] = "1800.00"
    sec2_id = uuid4()
    q_a["sections"].append({
        "id": str(sec2_id),
        "company_id": str(COMPANY_A),
        "quotation_id": str(QUOTE_A),
        "title": "Testing & Commissioning",
        "description": None,
        "sort_order": 2,
    })
    q_a["items"][-1]["section_id"] = str(sec2_id)

    multi_pdf = client.get(
        f"/api/v1/quotations/{QUOTE_A}/documents/pdf?template_id={classic['id']}",
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert multi_pdf.status_code == 200
    multi_pdf_txt = "\n".join(p.get_text("text") for p in pymupdf.open(stream=multi_pdf.content, filetype="pdf"))
    assert "Discount: 10% (-" in multi_pdf_txt
    assert "Section Subtotal (Excl. Tax) — Section A — Power Cabling" in multi_pdf_txt
    assert "3,800.00" in multi_pdf_txt
    assert "Section Subtotal (Excl. Tax) — Testing & Commissioning" in multi_pdf_txt

    multi_docx = client.get(
        f"/api/v1/quotations/{QUOTE_A}/documents/docx?template_id={classic['id']}",
        headers={"X-Company-ID": str(COMPANY_A)},
    )
    assert multi_docx.status_code == 200
    docx_obj = DocxDocument(BytesIO(multi_docx.content))
    docx_txt = "\n".join(cell.text for tbl in docx_obj.tables for row in tbl.rows for cell in row.cells)
    assert "M/s." in docx_txt
    assert "Amount (Excl. Tax)" in docx_txt
    assert "Discount: 10% (-" in docx_txt
    assert "GST: 18% extra" in docx_txt
    assert "Section Subtotal (Excl. Tax) — Section A — Power Cabling" in docx_txt
    assert "Section Subtotal (Excl. Tax) — Testing & Commissioning" in docx_txt
