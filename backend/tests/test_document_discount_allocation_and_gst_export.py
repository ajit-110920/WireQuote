"""Regression tests reconciling PDF/DOCX exports with net-first GST (WQ-S01) and discount notes (WQ-U05)."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from uuid import uuid4

from docx import Document
from pypdf import PdfReader

from app.services.quotation_calculator import (
    CalculationLineInput,
    calculate_quotation_totals,
)
from app.schemas.quotation_document import (
    DocumentCompanyInfo,
    DocumentCustomerInfo,
    DocumentLineItem,
    QuotationDocumentData,
    QuotationDocumentTemplateResponse,
)
from app.services.amount_in_words import amount_in_words
from app.services.quotation_docx import render_quotation_docx
from app.services.quotation_pdf import render_quotation_pdf


def _make_template() -> QuotationDocumentTemplateResponse:
    now = "2026-12-31T00:00:00Z"
    return QuotationDocumentTemplateResponse(
        id=uuid4(),
        company_id=uuid4(),
        name="Classic Contractor",
        description="Test template",
        layout_key="classic_contractor",
        paper_size="A4",
        is_default=True,
        is_active=True,
        primary_color="#1E293B",
        accent_color="#B45309",
        margin_top_mm=14,
        margin_bottom_mm=14,
        margin_left_mm=14,
        margin_right_mm=14,
        use_company_logo=False,
        letterhead_path=None,
        signature_path=None,
        signatory_name="Authorized Signatory",
        signatory_label="Proprietor",
        customer_signatory_label="Customer Acceptance",
        footer_text="Subject to site terms",
        default_payment_terms="30% advance",
        default_terms_and_conditions="Standard electrical warranty.",
        default_customer_notes=None,
        show_project_details=True,
        show_site_address=True,
        show_item_code=False,
        show_hsn_sac=False,
        show_discount_column=True,
        show_gst_column=True,
        show_gst_breakup=True,
        show_amount_in_words=True,
        show_advance_balance=True,
        show_payment_terms=True,
        show_terms_and_conditions=True,
        show_customer_notes=False,
        show_signature_block=True,
        show_customer_signature=True,
        show_page_numbers=True,
        show_draft_watermark=False,
        template_version=1,
        document_title="QUOTATION",
        show_company_address=True,
        show_company_gstin=True,
        show_company_contact=True,
        show_item_description=True,
        created_by=uuid4(),
        updated_by=uuid4(),
        created_at=now,
        updated_at=now,
    )


def _build_doc(*, gst_pricing_mode: str, discount_type: str, discount_value: str) -> QuotationDocumentData:
    calc = calculate_quotation_totals(
        [
            CalculationLineInput(
                index=0,
                name="FR Copper Wire 2.5 sq mm",
                quantity=Decimal("1"),
                unit_price=Decimal("12.34"),
                discount_type="none",
                discount_value=Decimal("0"),
                tax_treatment="taxable",
                gst_rate=Decimal("18"),
            )
        ],
        gst_pricing_mode=gst_pricing_mode,
        tax_mode="auto",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        quote_discount_type=discount_type,
        quote_discount_value=Decimal(discount_value),
    )
    tpl = _make_template()
    doc_items = [
        DocumentLineItem(
            serial_number=1,
            id=uuid4(),
            section_id=None,
            item_type="material",
            item_code=None,
            name="FR Copper Wire 2.5 sq mm",
            description=None,
            hsn_sac_code=None,
            unit_name="Meter",
            unit_symbol="Mtr",
            quantity=Decimal("1.000"),
            unit_price=Decimal("12.34"),
            discount_type="none",
            discount_value=Decimal("0.00"),
            tax_treatment="taxable",
            gst_rate=Decimal("18.00"),
            line_gross=it.line_gross,
            line_item_discount=it.line_item_discount,
            line_net_amount=it.line_net_amount,
            line_quote_discount=it.line_quote_discount,
            line_taxable_amount=it.line_taxable_amount,
            line_tax_amount=it.line_tax_amount,
            line_total=it.line_total,
        )
        for it in calc.items
    ]
    return QuotationDocumentData(
        quotation_id=uuid4(),
        quotation_number="WQ-2026-0099",
        financial_year="2026-27",
        status="draft",
        is_active=True,
        is_draft=True,
        is_finalized=False,
        finalized_at=None,
        document_mode="draft_live",
        version=1,
        revision_number=1,
        title="Discount Allocation Reconciliation Test",
        project_name="Unit Test Site",
        reference_number=None,
        quotation_date=date(2026, 12, 31),
        validity_date=date(2027, 1, 15),
        currency_code="INR",
        company_state="Maharashtra",
        place_of_supply_state="Maharashtra",
        gst_pricing_mode=gst_pricing_mode,
        tax_mode="auto",
        resolved_tax_supply=calc.resolved_tax_supply,
        discount_type=discount_type,
        discount_value=Decimal(discount_value),
        gross_subtotal=calc.gross_subtotal,
        item_discount_total=calc.item_discount_total,
        net_before_quote_discount=calc.net_before_quote_discount,
        quote_discount_amount=calc.quote_discount_amount,
        taxable_amount=calc.taxable_amount,
        tax_amount=calc.tax_amount,
        cgst_amount=calc.cgst_amount,
        sgst_amount=calc.sgst_amount,
        igst_amount=calc.igst_amount,
        grand_total=calc.grand_total,
        requested_advance_type="none",
        requested_advance_value=Decimal("0.00"),
        requested_advance_amount=Decimal("0.00"),
        total_received=Decimal("0.00"),
        outstanding_balance=calc.grand_total,
        payments=[],
        amount_in_words=amount_in_words(calc.grand_total, "INR"),
        payment_terms="30% advance",
        terms_and_conditions="Standard electrical warranty.",
        customer_notes=None,
        company=DocumentCompanyInfo(id=uuid4(), name="VoltCare Electricals"),
        customer=DocumentCustomerInfo(id=uuid4(), customer_type="business", name="Orion Builders"),
        sections=[],
        items=doc_items,
        template=tpl,
    )


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx_text(docx_bytes: bytes) -> str:
    doc = Document(BytesIO(docx_bytes))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_wq_u05_and_wq_s01_pdf_and_docx_reconcile_net_first_discount_note() -> None:
    doc = _build_doc(gst_pricing_mode="inclusive", discount_type="percentage", discount_value="10.00")
    assert doc.grand_total == Decimal("11.10")
    assert doc.quote_discount_amount == Decimal("1.05")

    pdf_text = _extract_pdf_text(render_quotation_pdf(doc))
    docx_text = _extract_docx_text(render_quotation_docx(doc))

    for label, text in (("PDF", pdf_text), ("DOCX", docx_text)):
        normalized = " ".join(text.split())
        assert "11.10" in normalized, f"{label} missing grand total 11.10"
        assert "Note on Quotation Discount:" in normalized, f"{label} missing WQ-U05 printed note"
        assert "GST-exclusive net value" in normalized, f"{label} missing inclusive net-first explanation"
        assert "applied once" in normalized, f"{label} missing single-application assurance"


def test_wq_u05_omits_discount_note_when_no_quote_discount() -> None:
    doc = _build_doc(gst_pricing_mode="exclusive", discount_type="none", discount_value="0.00")
    assert doc.quote_discount_amount == Decimal("0.00")

    pdf_text = _extract_pdf_text(render_quotation_pdf(doc))
    docx_text = _extract_docx_text(render_quotation_docx(doc))

    assert "Note on Quotation Discount:" not in pdf_text
    assert "Note on Quotation Discount:" not in docx_text
