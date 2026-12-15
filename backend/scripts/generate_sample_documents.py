"""Generate synthetic sample quotation PDF & DOCX files across all templates & edge cases."""

from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import time
from uuid import uuid4

from docx import Document as DocxDocument
from PIL import Image, ImageDraw
import pymupdf

from app.schemas.quotation_document import (
    DocumentBrandingAssets,
    DocumentCompanyInfo,
    DocumentCustomerInfo,
    DocumentLineItem,
    DocumentSectionInfo,
    NormalizedDocumentImage,
    QuotationDocumentData,
    QuotationDocumentTemplateResponse,
)
from app.services.amount_in_words import amount_in_words
from app.services.quotation_calculator import CalculationLineInput, calculate_quotation_totals
from app.services.quotation_document_data import validate_and_normalize_branding_image
from app.services.quotation_docx import render_quotation_docx
from app.services.quotation_pdf import render_quotation_pdf

OUT_DIR = Path(__file__).resolve().parents[1] / "samples" / "milestone_3_5"


def _make_synthetic_logo() -> NormalizedDocumentImage:
    img = Image.new("RGBA", (220, 90), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([(4, 4), (78, 84)], radius=12, fill=(30, 41, 59, 255))
    draw.polygon([(46, 14), (24, 48), (42, 48), (34, 74), (60, 40), (42, 40)], fill=(245, 158, 11, 255))
    draw.text((92, 22), "APEX", fill=(30, 41, 59, 255))
    draw.text((92, 46), "SYNTHETIC", fill=(180, 83, 9, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    res = validate_and_normalize_branding_image(buf.getvalue())
    assert res is not None
    return res


def _make_synthetic_signature() -> NormalizedDocumentImage:
    img = Image.new("RGBA", (240, 80), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    draw.line([(16, 56), (48, 22), (62, 54), (96, 26), (120, 50), (175, 42), (220, 38)], fill=(30, 41, 59, 255), width=3)
    draw.line([(12, 66), (224, 64)], fill=(148, 163, 184, 255), width=1)
    buf = BytesIO()
    img.save(buf, format="PNG")
    res = validate_and_normalize_branding_image(buf.getvalue())
    assert res is not None
    return res


def _make_template(
    *,
    name: str,
    layout_key: str,
    title: str,
    accent: str,
    primary: str = "#1E293B",
) -> QuotationDocumentTemplateResponse:
    now = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
    return QuotationDocumentTemplateResponse(
        id=uuid4(),
        company_id=uuid4(),
        name=name,
        layout_key=layout_key,  # type: ignore[arg-type]
        description=f"Synthetic {name}",
        is_default=(layout_key == "classic_contractor"),
        is_active=True,
        template_version=1,
        document_title=title,
        paper_size="A4",
        primary_color=primary,
        accent_color=accent,
        margin_top_mm=Decimal("15.0"),
        margin_bottom_mm=Decimal("16.0"),
        margin_left_mm=Decimal("13.0"),
        margin_right_mm=Decimal("13.0"),
        use_company_logo=True,
        letterhead_path=None,
        signature_path=None,
        header_text="Licensed Class-I Electrical Contractors & Switchboard Engineers (Synthetic Sample)",
        footer_text="Regd. Office: MIDC Industrial Zone, Pune - Synthetic Sample Document",
        signatory_label="Authorized Signatory",
        signatory_name="R. K. Deshmukh",
        show_customer_signature=(layout_key == "classic_contractor"),
        customer_signatory_label=(
            "Customer Signature" if layout_key == "classic_contractor" else "Customer Acceptance / Signature"
        ),
        show_company_address=True,
        show_company_gstin=True,
        show_company_contact=True,
        show_hsn_sac=(layout_key != "classic_contractor"),
        show_item_code=(layout_key != "classic_contractor"),
        show_item_description=True,
        show_discount_column=(layout_key != "classic_contractor"),
        show_gst_column=(layout_key != "classic_contractor"),
        show_gst_breakup=True,
        show_amount_in_words=True,
        show_payment_terms=True,
        show_terms_and_conditions=True,
        show_customer_notes=True,
        show_signature_block=True,
        show_page_numbers=True,
        show_draft_watermark=True,
        default_payment_terms=None,
        default_terms_and_conditions=None,
        default_customer_notes=None,
        created_by=uuid4(),
        updated_by=uuid4(),
        created_at=now,
        updated_at=now,
    )


def _build_sample_doc(
    *,
    quote_number: str,
    title: str,
    template: QuotationDocumentTemplateResponse,
    raw_sections: list[tuple[str, str | None]],
    raw_items: list[dict],
    quote_discount_type: str = "none",
    quote_discount_value: Decimal = Decimal("0.00"),
    place_of_supply: str = "Maharashtra",
    is_draft: bool = True,
) -> QuotationDocumentData:
    company_id = template.company_id
    sections = [
        DocumentSectionInfo(id=uuid4(), title=st, description=sd, sort_order=idx)
        for idx, (st, sd) in enumerate(raw_sections)
    ]

    calc_inputs = [
        CalculationLineInput(
            index=idx,
            name=it["name"],
            quantity=it["quantity"],
            unit_price=it["unit_price"],
            discount_type=it.get("discount_type", "none"),
            discount_value=it.get("discount_value", Decimal("0.00")),
            tax_treatment=it.get("tax_treatment", "taxable"),
            gst_rate=it.get("gst_rate", Decimal("18.00")),
        )
        for idx, it in enumerate(raw_items)
    ]
    calc = calculate_quotation_totals(
        calc_inputs,
        gst_pricing_mode="exclusive",
        tax_mode="auto",
        company_state="Maharashtra",
        place_of_supply_state=place_of_supply,
        quote_discount_type=quote_discount_type,  # type: ignore[arg-type]
        quote_discount_value=quote_discount_value,
    )

    doc_items: list[DocumentLineItem] = []
    for idx, (raw, line_calc) in enumerate(zip(raw_items, calc.items, strict=True), start=1):
        sec_idx = raw.get("section_idx")
        sec_id = sections[sec_idx].id if sec_idx is not None else None
        doc_items.append(
            DocumentLineItem(
                serial_number=idx,
                id=uuid4(),
                section_id=sec_id,
                item_type=raw.get("item_type", "material"),
                item_code=raw.get("code"),
                name=raw["name"],
                description=raw.get("description"),
                hsn_sac_code=raw.get("hsn_sac"),
                unit_name=raw.get("unit_name", "Nos"),
                unit_symbol=raw.get("unit_symbol"),
                quantity=raw["quantity"],
                unit_price=raw["unit_price"],
                discount_type=raw.get("discount_type", "none"),
                discount_value=raw.get("discount_value", Decimal("0.00")),
                tax_treatment=raw.get("tax_treatment", "taxable"),
                gst_rate=raw.get("gst_rate", Decimal("18.00")),
                line_gross=line_calc.line_gross,
                line_item_discount=line_calc.line_item_discount,
                line_net_amount=line_calc.line_net_amount,
                line_quote_discount=line_calc.line_quote_discount,
                line_taxable_amount=line_calc.line_taxable_amount,
                line_tax_amount=line_calc.line_tax_amount,
                line_total=line_calc.line_total,
            )
        )

    return QuotationDocumentData(
        quotation_id=uuid4(),
        quotation_number=quote_number,
        financial_year="26-27",
        status="draft" if is_draft else "sent",
        is_active=True,
        is_draft=is_draft,
        version=2,
        revision_number=1,
        title=title,
        project_name="Synthetic Industrial Substation & LT Distribution Package",
        reference_number="RFQ/SYN/2026/084",
        quotation_date=date(2026, 12, 14),
        validity_date=date(2027, 1, 13),
        currency_code="INR",
        company_state="Maharashtra",
        place_of_supply_state=place_of_supply,
        gst_pricing_mode="exclusive",
        tax_mode="auto",
        resolved_tax_supply=calc.resolved_tax_supply,
        discount_type=quote_discount_type,
        discount_value=quote_discount_value,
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
        amount_in_words=amount_in_words(calc.grand_total, "INR"),
        payment_terms="30% mobilization advance with PO; 60% against delivery on site; 10% after testing & commissioning.",
        terms_and_conditions=(
            "1. Prices are quoted F.O.R. site and remain valid for 30 days from quotation date.\n"
            "2. GST will be charged at prevailing statutory rates at the time of invoicing.\n"
            "3. Civil trenches, statutory utility liaison fees & shutdown permits to be arranged by client unless explicitly included.\n"
            "4. Standard workmanship warranty of 12 months from commissioning date applies."
        ),
        customer_notes="Synthetic sample schedule prepared for visual & layout verification. Inspect conduit routes before final pole erection.",
        company=DocumentCompanyInfo(
            id=company_id,
            name="Apex Synthetic Electricals Pvt. Ltd.",
            email="estimates@apex-synthetic.example",
            phone="+91-20-5550-0199",
            address="Plot E-42, Sector 7, MIDC Bhosari\nPune, Maharashtra 411026",
            website="https://apex-synthetic.example",
            tax_id="27AABCA9999K1Z5",
        ),
        customer=DocumentCustomerInfo(
            id=uuid4(),
            customer_type="business",
            name="S. V. Kulkarni",
            business_name="Metro Synthetic Infra & Logistics Ltd.",
            contact_person="S. V. Kulkarni (Project Electrical Lead)",
            email="procurement@metro-synthetic.example",
            phone="+91-98220-00001",
            billing_address="Tower B, Plot 18, Chakan Industrial Area Phase II",
            site_address="Warehouse Block 4, Talegaon-Chakan Corridor",
            city="Pune",
            state=place_of_supply,
            postal_code="410501",
            country="India",
            tax_id="27AABCM1234F1Z2" if place_of_supply == "Maharashtra" else "29AABCM1234F1Z8",
        ),
        sections=sections,
        items=doc_items,
        template=template,
    )


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for stale in OUT_DIR.glob("*"):
        if stale.is_file():
            stale.unlink()

    assets = DocumentBrandingAssets(
        logo=_make_synthetic_logo(),
        signature=_make_synthetic_signature(),
    )

    tpl_classic = _make_template(
        name="Classic Contractor",
        layout_key="classic_contractor",
        title="QUOTATION",
        accent="#B45309",
    )
    tpl_modern = _make_template(
        name="Modern Professional",
        layout_key="modern_professional",
        title="COMMERCIAL QUOTATION",
        primary="#0F172A",
        accent="#0284C7",
    )
    tpl_boq = _make_template(
        name="Detailed BOQ",
        layout_key="detailed_boq",
        title="BILL OF QUANTITIES & QUOTATION",
        primary="#1E293B",
        accent="#047857",
    )

    scenarios: list[tuple[str, QuotationDocumentData]] = []

    # 1. Short quotation (Classic Contractor)
    scenarios.append((
        "01_short_classic_contractor",
        _build_sample_doc(
            quote_number="WQ-26-27-0001",
            title="DB Upgrade & RCBO Protection Works",
            template=tpl_classic,
            raw_sections=[("Distribution Board Works", None)],
            raw_items=[
                {"section_idx": 0, "code": "MAT-DB-08", "name": "8-Way TPN Double Door Distribution Board", "description": "IP43 powder-coated sheet steel enclosure with neutral & earth link", "hsn_sac": "85371000", "unit_name": "Nos", "quantity": Decimal("2"), "unit_price": Decimal("4850.00"), "gst_rate": Decimal("18.00")},
                {"section_idx": 0, "code": "SRV-INST-01", "name": "DB Erection, Dressing & Megger Testing", "description": "Complete ferrule tagging, busbar termination & earth continuity verification", "hsn_sac": "995461", "item_type": "service", "unit_name": "Job", "quantity": Decimal("2"), "unit_price": Decimal("2200.00"), "gst_rate": Decimal("18.00")},
            ],
            is_draft=False,
        ),
    ))

    # 2. Typical contractor quotation (Modern Professional, 3 sections, 12 items)
    typical_items = [
        {"section_idx": 0, "code": "CBL-35X4C", "name": "3.5C x 95 sq.mm XLPE Armoured Aluminium Cable", "description": "1.1kV grade IS:7098 Part-1 armoured power cable", "hsn_sac": "85444999", "unit_name": "Meter", "unit_symbol": "m", "quantity": Decimal("185.5"), "unit_price": Decimal("640.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 0, "code": "CBL-4C16CU", "name": "4C x 16 sq.mm PVC/XLPE Copper Armoured Cable", "description": "Sub-main feeder to utility pump & HVAC panel", "hsn_sac": "85444999", "unit_name": "Meter", "unit_symbol": "m", "quantity": Decimal("90"), "unit_price": Decimal("920.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 0, "code": "GLD-BW32", "name": "Heavy Duty Double Compression Brass Cable Gland + Lug Kit", "hsn_sac": "85369090", "unit_name": "Set", "quantity": Decimal("16"), "unit_price": Decimal("410.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 1, "code": "SWG-MCCB250", "name": "250A 4P 36kA Thermal-Magnetic MCCB with Rotary Handle", "description": "Compartmentalized feeder incomer with spreader terminals", "hsn_sac": "85362020", "unit_name": "Nos", "quantity": Decimal("2"), "unit_price": Decimal("14250.00"), "discount_type": "percentage", "discount_value": Decimal("5.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 1, "code": "TRAY-300GI", "name": "300 x 50 x 2.0mm Perforated Hot-Dip GI Cable Tray", "description": "Supplied with coupler plates, M8 GI fasteners & ceiling suspension rods", "hsn_sac": "73089090", "unit_name": "Meter", "unit_symbol": "m", "quantity": Decimal("120"), "unit_price": Decimal("515.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 1, "code": "LED-HB150", "name": "150W Industrial IP66 Highbay LED Luminaire (5700K)", "description": "Surge protection >=10kV, die-cast housing, LM80 certified", "hsn_sac": "94054200", "unit_name": "Nos", "quantity": Decimal("24"), "unit_price": Decimal("4300.00"), "gst_rate": Decimal("12.00")},
        {"section_idx": 2, "code": "SRV-TRENCH", "name": "Cable Tray Installation, Laying & Termination", "description": "Includes clamped riser drops, gland punching & continuity check", "hsn_sac": "995461", "item_type": "service", "unit_name": "Meter", "unit_symbol": "m", "quantity": Decimal("275.5"), "unit_price": Decimal("145.00"), "gst_rate": Decimal("18.00")},
        {"section_idx": 2, "code": "SRV-EARTHING", "name": "Chemical Copper-Bonded Earthing Pit (3m Electrode)", "description": "Excavation, backfill compound, brick inspection chamber & <1 Ohm test report", "hsn_sac": "995461", "item_type": "service", "unit_name": "Pit", "quantity": Decimal("4"), "unit_price": Decimal("8500.00"), "gst_rate": Decimal("18.00")},
    ]
    scenarios.append((
        "02_typical_modern_professional",
        _build_sample_doc(
            quote_number="WQ-26-27-0002",
            title="Factory Bay Highbay Lighting, Cable Trays & Main LT Feeder Installation",
            template=tpl_modern,
            raw_sections=[
                ("Section A: LT Power Cabling & Accessories", "Main intake to floor sub-panels"),
                ("Section B: Switchgear, Trays & Industrial Luminaires", None),
                ("Section C: Erection, Earthing & Commissioning", "Site installation works"),
            ],
            raw_items=typical_items,
            quote_discount_type="percentage",
            quote_discount_value=Decimal("2.50"),
        ),
    ))

    # 3. Large multi-page quotation (Detailed BOQ — 120 items)
    large_items: list[dict] = []
    for i in range(1, 121):
        sec_idx = (i - 1) // 30
        large_items.append({
            "section_idx": sec_idx,
            "code": f"BOQ-{i:03d}",
            "name": f"Electrical Feeder Item #{i:03d} — Copper FRLS Circuit / Modular Accessory",
            "description": f"Supply & installation specification batch #{i:03d} including heat-shrink sleeves & testing.",
            "hsn_sac": "85444999" if i % 3 != 0 else "995461",
            "item_type": "service" if i % 3 == 0 else "material",
            "unit_name": "Meter" if i % 2 == 0 else "Nos",
            "unit_symbol": "m" if i % 2 == 0 else "Nos",
            "quantity": Decimal(str((i % 9) + 1.5)),
            "unit_price": Decimal(str(250 + (i * 17))),
            "discount_type": "percentage" if i % 5 == 0 else "none",
            "discount_value": Decimal("5.00") if i % 5 == 0 else Decimal("0.00"),
            "gst_rate": Decimal("18.00"),
        })
    scenarios.append((
        "03_large_120items_detailed_boq",
        _build_sample_doc(
            quote_number="WQ-26-27-0003",
            title="Multi-Floor Commercial Complex Complete Electrical BOQ Schedule (120 Line Items)",
            template=tpl_boq,
            raw_sections=[
                ("Part 1: HT/LT Main Distribution & Rising Mains", None),
                ("Part 2: Floor Distribution Boards & Sub-Mains", None),
                ("Part 3: Point Wiring, Lighting & Data Conduits", None),
                ("Part 4: Earthing, Lightning Protection & Testing", None),
            ],
            raw_items=large_items,
            is_draft=False,
        ),
    ))

    # 4. Ultra-long multi-paragraph technical descriptions & special XML/Unicode characters
    long_desc = (
        "Heavy-duty compartmentalized Type-2 coordinated MCC cum PCC Panel fabricated out of 2.0mm CRCA sheet steel "
        "(IP54 gasketed, RAL-7035 epoxy powder coat), rated 415V 3-phase 50Hz AC, 50kA for 1 sec short-circuit withstand "
        "with electrolytic copper busbars (L1/L2/L3 + 100% Neutral + PE), digital multifunction meter (RS-485 Modbus), "
        "phase indicating lamps, emergency trip push-buttons & internal control wiring <600V using L&T / Schneider-grade "
        "terminals tested at 45°C ambient. NOTE: Verify door interlock & thermal clearance >= 1200mm before floor anchoring."
    )
    scenarios.append((
        "04_long_descriptions_classic",
        _build_sample_doc(
            quote_number="WQ-26-27-0004",
            title="Custom PCC & VFD Panel Fabrication with Special Characters (<415V & >50kA)",
            template=tpl_classic,
            raw_sections=[("Custom Engineered Switchboards", "IEC 61439-1 & IS 8623 compliant assemblies")],
            raw_items=[
                {"section_idx": 0, "code": "PNL-PCC-800A", "name": "800A Main PCC & Auto-Changeover Panel (L&T / ABB Class)", "description": long_desc, "hsn_sac": "85371000", "unit_name": "Panel", "quantity": Decimal("1"), "unit_price": Decimal("385000.00"), "gst_rate": Decimal("18.00")},
                {"section_idx": 0, "code": "PNL-APFC-150", "name": "150 kVAr Thyristor-Switched APFC Panel (6-Stage Detuned)", "description": long_desc + "\nIncludes 7% detuned copper reactor per bank & microprocessor PF controller.", "hsn_sac": "85371000", "unit_name": "Panel", "quantity": Decimal("1"), "unit_price": Decimal("164500.00"), "discount_type": "fixed", "discount_value": Decimal("4500.00"), "gst_rate": Decimal("18.00")},
            ],
        ),
    ))

    # 5. Mixed GST rates (0%, 5%, 12%, 18%, 28%, non_taxable), fixed+percentage discounts & IGST
    scenarios.append((
        "05_mixed_gst_igst_boq",
        _build_sample_doc(
            quote_number="WQ-26-27-0005",
            title="Inter-State Solar + Diesel Generator Synchronization Package (Mixed GST & IGST)",
            template=tpl_boq,
            place_of_supply="Karnataka",
            raw_sections=[("Inter-State Supply & Statutory Items", "Mixed GST slabs 0%/5%/12%/18%/28% + Non-taxable pass-through")],
            raw_items=[
                {"section_idx": 0, "code": "SOL-INV-50K", "name": "50kW On-Grid Solar String Inverter (5% GST Renewable Component)", "hsn_sac": "85044090", "unit_name": "Nos", "quantity": Decimal("2"), "unit_price": Decimal("115000.00"), "discount_type": "percentage", "discount_value": Decimal("4.00"), "gst_rate": Decimal("5.00")},
                {"section_idx": 0, "code": "LED-STR-60W", "name": "60W LED Street Light Fixture (12% GST)", "hsn_sac": "94054200", "unit_name": "Nos", "quantity": Decimal("15"), "unit_price": Decimal("3200.00"), "gst_rate": Decimal("12.00")},
                {"section_idx": 0, "code": "BAT-VRLA-200", "name": "200Ah 12V VRLA Battery Bank (28% GST)", "hsn_sac": "85072000", "unit_name": "Nos", "quantity": Decimal("8"), "unit_price": Decimal("16500.00"), "discount_type": "fixed", "discount_value": Decimal("2000.00"), "gst_rate": Decimal("28.00")},
                {"section_idx": 0, "code": "EXP-ZERO", "name": "Zero-Rated Testing & Documentation Pack (0% GST)", "hsn_sac": "998399", "item_type": "service", "unit_name": "Set", "quantity": Decimal("1"), "unit_price": Decimal("7500.00"), "tax_treatment": "zero_rated", "gst_rate": Decimal("0.00")},
                {"section_idx": 0, "code": "STAT-FEE", "name": "CEIG Statutory Inspection Challan Fee (Non-Taxable Reimbursable)", "hsn_sac": None, "item_type": "custom", "unit_name": "Lot", "quantity": Decimal("1"), "unit_price": Decimal("12500.00"), "tax_treatment": "non_taxable", "gst_rate": Decimal("0.00")},
            ],
            quote_discount_type="fixed",
            quote_discount_value=Decimal("5000.00"),
            is_draft=False,
        ),
    ))

    print(f"Writing sample files to: {OUT_DIR}")
    for slug, doc_data in scenarios:
        t0 = time.perf_counter()
        pdf_bytes = render_quotation_pdf(doc_data, assets)
        pdf_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        docx_bytes = render_quotation_docx(doc_data, assets)
        docx_ms = (time.perf_counter() - t1) * 1000.0

        pdf_path = OUT_DIR / f"{slug}.pdf"
        docx_path = OUT_DIR / f"{slug}.docx"
        pdf_path.write_bytes(pdf_bytes)
        docx_path.write_bytes(docx_bytes)

        # Verify PDF via PyMuPDF and render PNG previews (page 1 & last page if multi-page)
        pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        page_count = len(pdf_doc)
        pages_to_rasterize = sorted({0, max(0, page_count // 2), max(0, page_count - 1)})
        for page_idx in pages_to_rasterize:
            pix = pdf_doc[page_idx].get_pixmap(dpi=130)
            png_path = OUT_DIR / f"{slug}_p{page_idx + 1}.png"
            pix.save(str(png_path))

        # Verify DOCX readability via python-docx
        opened_docx = DocxDocument(BytesIO(docx_bytes))
        docx_table_count = len(opened_docx.tables)

        print(
            f"- {slug}: items={len(doc_data.items)}, pdf_pages={page_count}, "
            f"pdf={len(pdf_bytes)}B ({pdf_ms:.1f}ms), "
            f"docx={len(docx_bytes)}B ({docx_ms:.1f}ms, tables={docx_table_count}), "
            f"grand_total={doc_data.grand_total} {doc_data.currency_code}"
        )


if __name__ == "__main__":
    main()
