"""Editable python-docx renderer for WireQuote customer-facing quotations."""

from decimal import Decimal
from io import BytesIO
import re

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Mm, Pt, RGBColor

from app.schemas.quotation_document import (
    DocumentBrandingAssets,
    DocumentLineItem,
    NormalizedDocumentImage,
    QuotationDocumentData,
)
from app.services.quotation_document_data import (
    format_currency_value,
    format_hidden_column_disclosures,
    format_quantity_value,
    format_quote_discount_allocation_note,
    resolve_advance_balance_rows,
    resolve_document_amount_mode,
)

_CTRL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return _CTRL_CHAR_RE.sub("", value).replace("\r\n", "\n").replace("\r", "\n")


def _hex_rgb(hex_str: str, fallback: tuple[int, int, int]) -> RGBColor:
    cleaned = (hex_str or "").strip().lstrip("#")
    if len(cleaned) == 6:
        try:
            return RGBColor(int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
        except ValueError:
            pass
    return RGBColor(*fallback)


def _set_cell_shading(cell: object, hex_color: str) -> None:
    clean = hex_color.strip().lstrip("#").upper()
    tc_pr = cell._tc.get_or_add_tcPr()  # type: ignore[attr-defined]
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{clean}"/>')
    tc_pr.append(shading)


def _set_cell_margins(cell: object, top: int = 80, bottom: int = 80, left: int = 100, right: int = 100) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()  # type: ignore[attr-defined]
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_table_borders(table: object, border_hex: str = "CBD5E1", inside_v: bool = True) -> None:
    tbl_pr = table._tbl.tblPr  # type: ignore[attr-defined]
    v_xml = f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{border_hex}"/>' if inside_v else '<w:insideV w:val="none"/>'
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{border_hex}"/>'
        f'<w:left w:val="single" w:sz="6" w:space="0" w:color="{border_hex}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{border_hex}"/>'
        f'<w:right w:val="single" w:sz="6" w:space="0" w:color="{border_hex}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
        f'{v_xml}'
        f'</w:tblBorders>'
    )
    tbl_pr.append(borders)


def _mark_repeat_header(row: object) -> None:
    tr_pr = row._tr.get_or_add_trPr()  # type: ignore[attr-defined]
    tr_pr.append(OxmlElement("w:tblHeader"))


def _mark_cant_split(row: object) -> None:
    tr_pr = row._tr.get_or_add_trPr()  # type: ignore[attr-defined]
    tr_pr.append(OxmlElement("w:cantSplit"))


def _append_word_field(paragraph: object, field_name: str, font_size: Pt, color: RGBColor) -> None:
    run = paragraph.add_run()  # type: ignore[attr-defined]
    run.font.name = "Calibri"
    run.font.size = font_size
    run.font.color.rgb = color
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _scaled_image_mm(img: NormalizedDocumentImage, max_w_mm: float, max_h_mm: float) -> tuple[Mm, Mm]:
    ratio = img.width / max(img.height, 1)
    width_mm = max_w_mm
    height_mm = width_mm / ratio
    if height_mm > max_h_mm:
        height_mm = max_h_mm
        width_mm = height_mm * ratio
    return Mm(width_mm), Mm(height_mm)


def _format_discount_text(item: DocumentLineItem, currency_code: str) -> str:
    if item.discount_type == "percentage" and item.discount_value > 0:
        return f"{item.discount_value.normalize():f}% (-{format_currency_value(item.line_item_discount, currency_code)})"
    if item.discount_type == "fixed" and item.line_item_discount > 0:
        return format_currency_value(item.line_item_discount, currency_code)
    return "—"


def _format_gst_text(item: DocumentLineItem, resolved_supply: str) -> str:
    if item.tax_treatment == "non_taxable":
        return "Non-tax"
    if item.tax_treatment == "zero_rated" or item.gst_rate == Decimal("0.00"):
        return "0%"
    rate = f"{item.gst_rate.normalize():f}%"
    if resolved_supply == "cgst_sgst":
        half = (item.gst_rate / Decimal("2")).quantize(Decimal("0.01"))
        return f"{rate} ({half.normalize():f}%+{half.normalize():f}%)"
    if resolved_supply == "igst":
        return f"{rate} (IGST)"
    return rate


def render_quotation_docx(
    doc_data: QuotationDocumentData,
    assets: DocumentBrandingAssets | None = None,
) -> bytes:
    """Render an editable Word (.docx) document from shared QuotationDocumentData."""
    safe_assets = assets or DocumentBrandingAssets()
    tpl = doc_data.template

    document = Document()
    core = document.core_properties
    core.title = _clean_text(f"{doc_data.quotation_number} - {doc_data.title}")
    core.author = _clean_text(doc_data.company.name)
    core.subject = _clean_text(f"Quotation {doc_data.quotation_number}")

    section = document.sections[0]
    if tpl.paper_size == "LETTER":
        section.page_width = Inches(8.5)
        section.page_height = Inches(11.0)
        page_w_mm = 215.9
    else:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        page_w_mm = 210.0

    m_top = float(tpl.margin_top_mm)
    m_bottom = float(tpl.margin_bottom_mm)
    m_left = float(tpl.margin_left_mm)
    m_right = float(tpl.margin_right_mm)
    section.top_margin = Mm(m_top)
    section.bottom_margin = Mm(m_bottom)
    section.left_margin = Mm(m_left)
    section.right_margin = Mm(m_right)
    usable_w_mm = page_w_mm - m_left - m_right

    primary_hex = tpl.primary_color.lstrip("#")
    accent_hex = tpl.accent_color.lstrip("#")
    primary_rgb = _hex_rgb(tpl.primary_color, (30, 41, 59))
    accent_rgb = _hex_rgb(tpl.accent_color, (180, 83, 9))
    slate_900 = RGBColor(15, 23, 42)
    slate_600 = RGBColor(71, 85, 105)
    white_rgb = RGBColor(255, 255, 255)

    base_style = document.styles["Normal"]
    base_style.font.name = "Calibri"
    base_style.font.size = Pt(9.5)
    base_style.font.color.rgb = slate_900

    # Header & Footer
    if doc_data.is_draft and tpl.show_draft_watermark:
        hdr_p = section.header.paragraphs[0]
        hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = hdr_p.add_run("DRAFT QUOTATION — NOT FOR FINAL TAX FILING")
        r.font.size = Pt(8)
        r.font.bold = True
        r.font.color.rgb = RGBColor(148, 163, 184)

    ftr_p = section.footer.paragraphs[0]
    footer_left = _clean_text(tpl.footer_text)
    notice = _clean_text(doc_data.non_invoice_notice)
    left_copy = f"{footer_left} | {notice}" if footer_left else notice
    r_left = ftr_p.add_run(left_copy + ("   " if tpl.show_page_numbers else ""))
    r_left.font.size = Pt(8)
    r_left.font.color.rgb = slate_600
    if tpl.show_page_numbers:
        r_mid = ftr_p.add_run(f"   [{_clean_text(doc_data.quotation_number)}] Page ")
        r_mid.font.size = Pt(8)
        r_mid.font.color.rgb = slate_600
        _append_word_field(ftr_p, "PAGE", Pt(8), slate_600)
        r_of = ftr_p.add_run(" of ")
        r_of.font.size = Pt(8)
        r_of.font.color.rgb = slate_600
        _append_word_field(ftr_p, "NUMPAGES", Pt(8), slate_600)

    # 1. Optional Letterhead Image
    if safe_assets.letterhead is not None:
        lh_p = document.add_paragraph()
        lh_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        lh_p.paragraph_format.space_after = Pt(4)
        w_mm, h_mm = _scaled_image_mm(safe_assets.letterhead, usable_w_mm, 34.0)
        lh_p.add_run().add_picture(BytesIO(safe_assets.letterhead.png_bytes), width=w_mm, height=h_mm)

    # 2. Top Branding Header Table
    is_dark_banner = tpl.layout_key == "modern_professional" and safe_assets.letterhead is None
    has_logo = tpl.use_company_logo and safe_assets.logo is not None
    cols_count = 3 if has_logo else 2
    hdr_tbl = document.add_table(rows=1, cols=cols_count)
    hdr_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_tbl.autofit = False

    if has_logo and safe_assets.logo is not None:
        lw_mm, lh_mm = _scaled_image_mm(safe_assets.logo, 28.0, 18.0)
        logo_col_mm = 32.0
        right_col_mm = 56.0
        mid_col_mm = usable_w_mm - logo_col_mm - right_col_mm
        hdr_tbl.columns[0].width = Mm(logo_col_mm)
        hdr_tbl.columns[1].width = Mm(mid_col_mm)
        hdr_tbl.columns[2].width = Mm(right_col_mm)
        logo_cell = hdr_tbl.rows[0].cells[0]
        logo_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        logo_p = logo_cell.paragraphs[0]
        logo_p.add_run().add_picture(BytesIO(safe_assets.logo.png_bytes), width=lw_mm, height=lh_mm)
        comp_cell = hdr_tbl.rows[0].cells[1]
        right_cell = hdr_tbl.rows[0].cells[2]
    else:
        right_col_mm = 58.0
        hdr_tbl.columns[0].width = Mm(usable_w_mm - right_col_mm)
        hdr_tbl.columns[1].width = Mm(right_col_mm)
        comp_cell = hdr_tbl.rows[0].cells[0]
        right_cell = hdr_tbl.rows[0].cells[1]

    for c in hdr_tbl.rows[0].cells:
        _set_cell_margins(c, top=110, bottom=110, left=120, right=120)
        if is_dark_banner:
            _set_cell_shading(c, primary_hex)

    comp_p = comp_cell.paragraphs[0]
    comp_p.paragraph_format.space_after = Pt(2)
    r_name = comp_p.add_run(_clean_text(doc_data.company.name))
    r_name.bold = True
    r_name.font.size = Pt(15)
    r_name.font.color.rgb = white_rgb if is_dark_banner else primary_rgb

    comp_meta_lines: list[str] = []
    if tpl.show_company_address and doc_data.company.address:
        comp_meta_lines.append(_clean_text(doc_data.company.address))
    if tpl.show_company_contact:
        contact = [b for b in [_clean_text(doc_data.company.phone), _clean_text(doc_data.company.email), _clean_text(doc_data.company.website)] if b]
        if contact:
            comp_meta_lines.append(" | ".join(contact))
    if tpl.show_company_gstin and doc_data.company.tax_id:
        comp_meta_lines.append(f"GSTIN: {_clean_text(doc_data.company.tax_id)}")
    if tpl.header_text:
        comp_meta_lines.append(_clean_text(tpl.header_text))
    if comp_meta_lines:
        mp = comp_cell.add_paragraph("\n".join(comp_meta_lines))
        mp.paragraph_format.space_before = Pt(1)
        mp.paragraph_format.space_after = Pt(0)
        for run in mp.runs:
            run.font.size = Pt(8.5)
            run.font.color.rgb = RGBColor(226, 232, 240) if is_dark_banner else slate_600

    rp = right_cell.paragraphs[0]
    rp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rp.paragraph_format.space_after = Pt(2)
    doc_heading = (
        "QUOTATION PAYMENT & BALANCE STATEMENT"
        if doc_data.document_mode == "balance_statement"
        else tpl.document_title
    )
    r_title = rp.add_run(_clean_text(doc_heading))
    r_title.bold = True
    r_title.font.size = Pt(14)
    r_title.font.color.rgb = white_rgb if is_dark_banner else accent_rgb

    status_label = f"{_clean_text(doc_data.quotation_number)} (Rev {doc_data.revision_number})"
    if doc_data.is_draft:
        status_label += " [DRAFT]"
    elif not doc_data.is_active:
        status_label += " [ARCHIVED]"
    elif doc_data.document_mode == "balance_statement":
        status_label += " [ISSUED · BALANCE SUMMARY]"
    elif doc_data.status != "draft":
        status_label += f" [{doc_data.status.upper()}]"
    rp2 = right_cell.add_paragraph(status_label)
    rp2.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rp2.paragraph_format.space_after = Pt(1)
    for run in rp2.runs:
        run.bold = True
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(252, 211, 77) if is_dark_banner else slate_900

    rp3 = right_cell.add_paragraph(f"Template: {_clean_text(tpl.name)} v{tpl.template_version}")
    rp3.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    rp3.paragraph_format.space_after = Pt(0)
    for run in rp3.runs:
        run.font.size = Pt(7.5)
        run.font.color.rgb = RGBColor(203, 213, 225) if is_dark_banner else slate_600

    sp = document.add_paragraph()
    sp.paragraph_format.space_before = Pt(3)
    sp.paragraph_format.space_after = Pt(3)

    # 3. Customer & Metadata Grid
    info_tbl = document.add_table(rows=2, cols=2)
    info_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    info_tbl.autofit = False
    _set_table_borders(info_tbl, inside_v=True)
    left_info_w = usable_w_mm * 0.54
    right_info_w = usable_w_mm * 0.46
    for row in info_tbl.rows:
        row.cells[0].width = Mm(left_info_w)
        row.cells[1].width = Mm(right_info_w)

    h0 = info_tbl.rows[0].cells[0]
    h1 = info_tbl.rows[0].cells[1]
    _set_cell_shading(h0, primary_hex)
    _set_cell_shading(h1, primary_hex)
    _set_cell_margins(h0, top=65, bottom=65, left=100, right=100)
    _set_cell_margins(h1, top=65, bottom=65, left=100, right=100)
    r_h0 = h0.paragraphs[0].add_run(
        "TO / M/S." if tpl.layout_key == "classic_contractor" else "CUSTOMER & SITE DETAILS"
    )
    r_h0.bold = True
    r_h0.font.size = Pt(8.5)
    r_h0.font.color.rgb = white_rgb
    r_h1 = h1.paragraphs[0].add_run("QUOTATION DETAILS")
    r_h1.bold = True
    r_h1.font.size = Pt(8.5)
    r_h1.font.color.rgb = white_rgb

    cust = doc_data.customer
    c_lines: list[str] = []
    if cust.business_name:
        biz = _clean_text(cust.business_name).strip()
        if tpl.layout_key == "classic_contractor" and not biz.lower().startswith("m/s"):
            biz = f"M/s. {biz}"
        c_lines.append(biz)
        if cust.name and cust.name != cust.business_name:
            c_lines.append(f"Attn: {_clean_text(cust.name)}")
    else:
        c_lines.append(_clean_text(cust.name))
    if cust.contact_person and cust.contact_person != cust.name:
        c_lines.append(f"Contact: {_clean_text(cust.contact_person)}")
    addr = ", ".join(p for p in [_clean_text(cust.billing_address), _clean_text(cust.city), _clean_text(cust.state), _clean_text(cust.postal_code), _clean_text(cust.country)] if p)
    if addr:
        c_lines.append(addr)
    if cust.site_address and cust.site_address != cust.billing_address:
        c_lines.append(f"Site: {_clean_text(cust.site_address)}")
    c_contact = " | ".join(p for p in [_clean_text(cust.phone), _clean_text(cust.email)] if p)
    if c_contact:
        c_lines.append(c_contact)
    if cust.tax_id:
        c_lines.append(f"GSTIN/Tax ID: {_clean_text(cust.tax_id)}")

    supply_label = {
        "cgst_sgst": "Intra-State (CGST + SGST)",
        "igst": "Inter-State (IGST)",
        "unassigned": "State Unspecified",
    }.get(doc_data.resolved_tax_supply, doc_data.resolved_tax_supply.upper())
    q_lines = [
        f"Quote Date: {doc_data.quotation_date.isoformat()}",
        f"Valid Until: {doc_data.validity_date.isoformat() if doc_data.validity_date else 'Not specified'}",
        f"Currency: {_clean_text(doc_data.currency_code)} ({'Tax Incl.' if doc_data.gst_pricing_mode == 'inclusive' else 'Tax Excl.'})",
        f"Tax Supply: {supply_label}",
    ]
    if doc_data.project_name:
        q_lines.append(f"Project: {_clean_text(doc_data.project_name)}")
    if doc_data.reference_number:
        q_lines.append(f"Reference #: {_clean_text(doc_data.reference_number)}")
    if doc_data.place_of_supply_state:
        q_lines.append(f"Place of Supply: {_clean_text(doc_data.place_of_supply_state)}")

    b0 = info_tbl.rows[1].cells[0]
    b1 = info_tbl.rows[1].cells[1]
    _set_cell_margins(b0, top=80, bottom=80, left=100, right=100)
    _set_cell_margins(b1, top=80, bottom=80, left=100, right=100)
    b0_p = b0.paragraphs[0]
    for idx, line in enumerate(c_lines):
        if idx > 0:
            b0_p.add_run("\n")
        run = b0_p.add_run(line)
        run.font.size = Pt(8.8)
        if idx == 0:
            run.bold = True

    b1_p = b1.paragraphs[0]
    for idx, line in enumerate(q_lines):
        if idx > 0:
            b1_p.add_run("\n")
        run = b1_p.add_run(line)
        run.font.size = Pt(8.8)

    subj_p = document.add_paragraph()
    subj_p.paragraph_format.space_before = Pt(6)
    subj_p.paragraph_format.space_after = Pt(6)
    r_sub_lbl = subj_p.add_run("Subject: ")
    r_sub_lbl.bold = True
    r_sub_lbl.font.color.rgb = primary_rgb
    r_sub_val = subj_p.add_run(_clean_text(doc_data.title))
    r_sub_val.bold = True

    # 4. Editable BOQ Table with Repeated Table Headers
    is_classic_compact = tpl.layout_key == "classic_contractor"
    sr_label = "No." if is_classic_compact else "Sr."
    desc_label = "Particulars" if is_classic_compact else "Description of Item / Scope"
    qty_label = "Qty." if is_classic_compact else "Qty & Unit"
    is_pretax_line_mode, amount_col_label, section_sub_suffix = resolve_document_amount_mode(doc_data)

    col_defs: list[tuple[str, float, WD_ALIGN_PARAGRAPH]] = [(sr_label, 8.5, WD_ALIGN_PARAGRAPH.CENTER)]
    if tpl.show_item_code:
        col_defs.append(("Code", 20.5, WD_ALIGN_PARAGRAPH.LEFT))
    col_defs.append((desc_label, 0.0, WD_ALIGN_PARAGRAPH.LEFT))
    if tpl.show_hsn_sac:
        col_defs.append(("HSN/SAC", 17.5, WD_ALIGN_PARAGRAPH.CENTER))
    col_defs.append((qty_label, 16.0, WD_ALIGN_PARAGRAPH.RIGHT))
    col_defs.append(("Rate", 19.5, WD_ALIGN_PARAGRAPH.RIGHT))
    if tpl.show_discount_column:
        col_defs.append(("Disc.", 15.0, WD_ALIGN_PARAGRAPH.RIGHT))
    if tpl.show_gst_column:
        col_defs.append(("GST", 14.0, WD_ALIGN_PARAGRAPH.RIGHT))
    col_defs.append((amount_col_label, 24.0, WD_ALIGN_PARAGRAPH.RIGHT))

    fixed_mm = sum(w for _, w, _ in col_defs if w > 0)
    desc_mm = max(usable_w_mm - fixed_mm, 40.0)
    col_widths_mm = [desc_mm if w == 0.0 else w for _, w, _ in col_defs]

    boq_tbl = document.add_table(rows=1, cols=len(col_defs))
    boq_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    boq_tbl.autofit = False
    _set_table_borders(boq_tbl, inside_v=(tpl.layout_key != "modern_professional"))

    hdr_row = boq_tbl.rows[0]
    _mark_repeat_header(hdr_row)
    _mark_cant_split(hdr_row)
    for idx, ((title, _, align), w_mm) in enumerate(zip(col_defs, col_widths_mm, strict=True)):
        cell = hdr_row.cells[idx]
        cell.width = Mm(w_mm)
        _set_cell_shading(cell, primary_hex)
        _set_cell_margins(cell, top=80, bottom=80, left=70, right=70)
        p = cell.paragraphs[0]
        p.alignment = align
        p.paragraph_format.space_after = Pt(0)
        run = p.add_run(title)
        run.bold = True
        run.font.size = Pt(8.2)
        run.font.color.rgb = white_rgb

    sections_by_id = {sec.id: sec for sec in doc_data.sections}
    ordered_groups: list[tuple[str | None, str | None, list[DocumentLineItem]]] = []
    unsectioned = [it for it in doc_data.items if it.section_id is None or it.section_id not in sections_by_id]
    if unsectioned:
        ordered_groups.append((None, None, unsectioned))
    for sec in doc_data.sections:
        sec_items = [it for it in doc_data.items if it.section_id == sec.id]
        if sec_items:
            ordered_groups.append((sec.title, sec.description, sec_items))

    if not ordered_groups:
        row = boq_tbl.add_row()
        merged = row.cells[0].merge(row.cells[-1])
        merged.paragraphs[0].add_run("No line items added to this quotation.")
    else:
        named_section_count = sum(1 for title, _, _ in ordered_groups if title)
        for sec_title, sec_desc, sec_items in ordered_groups:
            if sec_title:
                s_row = boq_tbl.add_row()
                _mark_cant_split(s_row)
                merged = s_row.cells[0].merge(s_row.cells[-1])
                _set_cell_shading(merged, "F1F5F9")
                _set_cell_margins(merged, top=70, bottom=70, left=80, right=80)
                sp_cell = merged.paragraphs[0]
                sp_cell.paragraph_format.space_after = Pt(0)
                r_sec = sp_cell.add_run(_clean_text(sec_title))
                r_sec.bold = True
                r_sec.font.size = Pt(8.8)
                r_sec.font.color.rgb = primary_rgb
                if sec_desc:
                    r_sd = sp_cell.add_run(f"\n{_clean_text(sec_desc)}")
                    r_sd.font.size = Pt(7.8)
                    r_sd.font.color.rgb = slate_600

            for item in sec_items:
                row = boq_tbl.add_row()
                _mark_cant_split(row)
                values: list[tuple[str, str | None, WD_ALIGN_PARAGRAPH, bool]] = [
                    (str(item.serial_number), None, WD_ALIGN_PARAGRAPH.CENTER, False)
                ]
                if tpl.show_item_code:
                    values.append((_clean_text(item.item_code) or "—", None, WD_ALIGN_PARAGRAPH.LEFT, False))
                item_desc_parts: list[str] = []
                if tpl.show_item_description and item.description:
                    item_desc_parts.append(_clean_text(item.description))
                disclosures = format_hidden_column_disclosures(item, doc_data, prefer_symbol=True)
                if disclosures:
                    item_desc_parts.append(" · ".join(disclosures))
                item_desc = "\n".join(item_desc_parts) if item_desc_parts else None
                values.append((_clean_text(item.name), item_desc, WD_ALIGN_PARAGRAPH.LEFT, True))
                if tpl.show_hsn_sac:
                    values.append((_clean_text(item.hsn_sac_code) or "—", None, WD_ALIGN_PARAGRAPH.CENTER, False))
                unit_txt = _clean_text(item.unit_symbol or item.unit_name)
                values.append((f"{format_quantity_value(item.quantity)} {unit_txt}", None, WD_ALIGN_PARAGRAPH.RIGHT, False))
                values.append((format_currency_value(item.unit_price, doc_data.currency_code), None, WD_ALIGN_PARAGRAPH.RIGHT, False))
                if tpl.show_discount_column:
                    values.append((_format_discount_text(item, doc_data.currency_code), None, WD_ALIGN_PARAGRAPH.RIGHT, False))
                if tpl.show_gst_column:
                    values.append((_format_gst_text(item, doc_data.resolved_tax_supply), None, WD_ALIGN_PARAGRAPH.RIGHT, False))
                displayed_amt = item.line_net_amount if is_pretax_line_mode else item.line_total
                values.append((format_currency_value(displayed_amt, doc_data.currency_code), None, WD_ALIGN_PARAGRAPH.RIGHT, True))

                for idx, ((main_txt, sub_txt, align, bold_main), w_mm) in enumerate(
                    zip(values, col_widths_mm, strict=True)
                ):
                    cell = row.cells[idx]
                    cell.width = Mm(w_mm)
                    _set_cell_margins(cell, top=65, bottom=65, left=70, right=70)
                    p = cell.paragraphs[0]
                    p.alignment = align
                    p.paragraph_format.space_after = Pt(0)
                    run = p.add_run(main_txt)
                    run.bold = bold_main
                    run.font.size = Pt(8.5)
                    if sub_txt:
                        r_sub = p.add_run(f"\n{sub_txt}")
                        r_sub.font.size = Pt(7.8)
                        r_sub.font.color.rgb = slate_600

            if sec_title and named_section_count >= 2:
                sec_total = sum(
                    ((it.line_net_amount if is_pretax_line_mode else it.line_total) for it in sec_items),
                    Decimal("0.00"),
                )
                sub_row = boq_tbl.add_row()
                _mark_cant_split(sub_row)
                if len(sub_row.cells) > 2:
                    lbl_cell = sub_row.cells[0].merge(sub_row.cells[-2])
                else:
                    lbl_cell = sub_row.cells[0]
                val_cell = sub_row.cells[-1]
                _set_cell_shading(lbl_cell, "F8FAFC")
                _set_cell_shading(val_cell, "F8FAFC")
                _set_cell_margins(lbl_cell, top=60, bottom=60, left=70, right=70)
                _set_cell_margins(val_cell, top=60, bottom=60, left=70, right=70)
                val_cell.width = Mm(col_widths_mm[-1])

                lp = lbl_cell.paragraphs[0]
                lp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                lp.paragraph_format.space_after = Pt(0)
                lr = lp.add_run(f"Section Subtotal{section_sub_suffix} — {_clean_text(sec_title)}")
                lr.bold = True
                lr.font.size = Pt(8.2)
                lr.font.color.rgb = primary_rgb

                vp = val_cell.paragraphs[0]
                vp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                vp.paragraph_format.space_after = Pt(0)
                vr = vp.add_run(format_currency_value(sec_total, doc_data.currency_code))
                vr.bold = True
                vr.font.size = Pt(8.4)
                vr.font.color.rgb = primary_rgb

    # 5. Summary & Amount in Words Two-Column Block
    sp_after_boq = document.add_paragraph()
    sp_after_boq.paragraph_format.space_before = Pt(4)
    sp_after_boq.paragraph_format.space_after = Pt(2)

    sum_lines: list[tuple[str, str, str]] = [
        ("Gross Subtotal", format_currency_value(doc_data.gross_subtotal, doc_data.currency_code), "normal")
    ]
    if doc_data.item_discount_total > 0:
        sum_lines.append(("Item Discounts", f"-{format_currency_value(doc_data.item_discount_total, doc_data.currency_code)}", "normal"))
    if doc_data.quote_discount_amount > 0:
        sum_lines.append(("Quotation Discount", f"-{format_currency_value(doc_data.quote_discount_amount, doc_data.currency_code)}", "normal"))
    sum_lines.append(("Taxable Value", format_currency_value(doc_data.taxable_amount, doc_data.currency_code), "normal"))

    if tpl.show_gst_breakup:
        if doc_data.resolved_tax_supply == "cgst_sgst":
            sum_lines.append(("CGST", format_currency_value(doc_data.cgst_amount, doc_data.currency_code), "normal"))
            sum_lines.append(("SGST", format_currency_value(doc_data.sgst_amount, doc_data.currency_code), "normal"))
        elif doc_data.resolved_tax_supply == "igst":
            sum_lines.append(("IGST", format_currency_value(doc_data.igst_amount, doc_data.currency_code), "normal"))
        else:
            sum_lines.append(("Total GST", format_currency_value(doc_data.tax_amount, doc_data.currency_code), "normal"))
    else:
        sum_lines.append(("Total GST", format_currency_value(doc_data.tax_amount, doc_data.currency_code), "normal"))

    sum_lines.append(("Grand Total", format_currency_value(doc_data.grand_total, doc_data.currency_code), "grand"))
    for adv_lbl, adv_val in resolve_advance_balance_rows(doc_data, prefer_symbol=True):
        sum_lines.append((adv_lbl, adv_val, "advance"))

    if tpl.show_amount_in_words:
        words_p = document.add_paragraph()
        words_p.paragraph_format.space_after = Pt(4)
        rw_lbl = words_p.add_run(f"Amount in Words ({_clean_text(doc_data.currency_code)}): ")
        rw_lbl.bold = True
        rw_lbl.font.size = Pt(9)
        rw_lbl.font.color.rgb = primary_rgb
        rw_val = words_p.add_run(_clean_text(doc_data.amount_in_words))
        rw_val.bold = True
        rw_val.font.size = Pt(9)

    sum_tbl = document.add_table(rows=len(sum_lines), cols=2)
    sum_tbl.alignment = WD_TABLE_ALIGNMENT.RIGHT
    sum_tbl.autofit = False
    _set_table_borders(sum_tbl, inside_v=False)
    sum_w_mm = min(84.0, usable_w_mm * 0.5)
    for row_idx, (lbl, val, kind) in enumerate(sum_lines):
        is_grand = kind == "grand"
        is_adv = kind == "advance"
        row = sum_tbl.rows[row_idx]
        _mark_cant_split(row)
        c0, c1 = row.cells[0], row.cells[1]
        c0.width = Mm(sum_w_mm * 0.52)
        c1.width = Mm(sum_w_mm * 0.48)
        _set_cell_margins(c0, top=60, bottom=60, left=90, right=90)
        _set_cell_margins(c1, top=60, bottom=60, left=90, right=90)
        if is_grand:
            _set_cell_shading(c0, primary_hex if tpl.layout_key != "classic_contractor" else "F1F5F9")
            _set_cell_shading(c1, primary_hex if tpl.layout_key != "classic_contractor" else "F1F5F9")
        elif is_adv:
            _set_cell_shading(c0, "F8FAFC")
            _set_cell_shading(c1, "F8FAFC")
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        r0 = p0.add_run(lbl)
        r0.font.size = Pt(10 if is_grand else 8.8)
        r0.bold = is_grand or is_adv
        r0.font.color.rgb = (
            (white_rgb if tpl.layout_key != "classic_contractor" else primary_rgb)
            if is_grand
            else (slate_900 if is_adv else slate_600)
        )

        p1 = c1.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p1.paragraph_format.space_after = Pt(0)
        r1 = p1.add_run(val)
        r1.font.size = Pt(10 if is_grand else 8.8)
        r1.bold = is_grand or is_adv
        r1.font.color.rgb = (white_rgb if tpl.layout_key != "classic_contractor" else accent_rgb) if is_grand else slate_900

    discount_alloc_note = format_quote_discount_allocation_note(doc_data, prefer_symbol=True)
    if discount_alloc_note:
        disc_note_p = document.add_paragraph()
        disc_note_p.paragraph_format.space_before = Pt(4)
        disc_note_p.paragraph_format.space_after = Pt(2)
        r_dn = disc_note_p.add_run(discount_alloc_note)
        r_dn.font.size = Pt(8.0)
        r_dn.font.italic = True
        r_dn.font.color.rgb = slate_600

    if doc_data.document_mode == "balance_statement":
        p_hdr = document.add_paragraph()
        p_hdr.paragraph_format.space_before = Pt(8)
        p_hdr.paragraph_format.space_after = Pt(3)
        rh = p_hdr.add_run("Recorded Payment & Reversal Ledger (Confidential notes excluded)")
        rh.bold = True
        rh.font.size = Pt(9.2)
        rh.font.color.rgb = primary_rgb

        pay_tbl = document.add_table(rows=1, cols=5)
        pay_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        pay_tbl.autofit = False
        _set_table_borders(pay_tbl, inside_v=True)
        p_widths = [28.0, 24.0, 32.0, max(usable_w_mm - 114.0, 40.0), 30.0]
        p_hdr_row = pay_tbl.rows[0]
        _mark_repeat_header(p_hdr_row)
        _mark_cant_split(p_hdr_row)
        for idx, (col_t, w_mm) in enumerate(zip(["Date", "Entry", "Category", "Method", "Amount"], p_widths, strict=True)):
            c = p_hdr_row.cells[idx]
            c.width = Mm(w_mm)
            _set_cell_shading(c, primary_hex)
            _set_cell_margins(c, top=70, bottom=70, left=70, right=70)
            p = c.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if idx == 4 else WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_after = Pt(0)
            r = p.add_run(col_t)
            r.bold = True
            r.font.size = Pt(8.2)
            r.font.color.rgb = white_rgb

        if not doc_data.payments:
            er = pay_tbl.add_row()
            m_cell = er.cells[0].merge(er.cells[-1])
            m_cell.paragraphs[0].add_run("No payments recorded yet against this quotation.")
        else:
            for p_entry in doc_data.payments:
                pr = pay_tbl.add_row()
                _mark_cant_split(pr)
                sign_prefix = "-" if p_entry.entry_type == "reversal" else ""
                vals = [
                    p_entry.payment_date.isoformat(),
                    p_entry.entry_type.title(),
                    p_entry.payment_category.title(),
                    p_entry.payment_method.replace("_", " ").upper(),
                    f"{sign_prefix}{format_currency_value(p_entry.amount, doc_data.currency_code)}",
                ]
                for idx, (txt, w_mm) in enumerate(zip(vals, p_widths, strict=True)):
                    c = pr.cells[idx]
                    c.width = Mm(w_mm)
                    _set_cell_margins(c, top=60, bottom=60, left=70, right=70)
                    p = c.paragraphs[0]
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if idx == 4 else WD_ALIGN_PARAGRAPH.LEFT
                    p.paragraph_format.space_after = Pt(0)
                    r = p.add_run(txt)
                    r.font.size = Pt(8.3)

    # 6. Editable Terms & Customer Notes
    blocks: list[tuple[str, str]] = []
    if tpl.show_payment_terms and doc_data.payment_terms:
        blocks.append(("Payment Terms", _clean_text(doc_data.payment_terms)))
    if tpl.show_customer_notes and doc_data.customer_notes:
        blocks.append(("Customer Notes", _clean_text(doc_data.customer_notes)))
    if tpl.show_terms_and_conditions and doc_data.terms_and_conditions:
        blocks.append(("Terms & Conditions", _clean_text(doc_data.terms_and_conditions)))

    for heading, body_txt in blocks:
        hp = document.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(2)
        hp.paragraph_format.keep_with_next = True
        rh = hp.add_run(heading)
        rh.bold = True
        rh.font.size = Pt(9.5)
        rh.font.color.rgb = primary_rgb

        bp = document.add_paragraph(body_txt)
        bp.paragraph_format.space_after = Pt(3)
        for run in bp.runs:
            run.font.size = Pt(8.8)
            run.font.color.rgb = slate_600

    # 7. Signatory Block (Proprietor/Authorized + Optional Customer Acceptance)
    if tpl.show_signature_block or tpl.show_customer_signature:
        sig_cols = 2 if (tpl.show_signature_block and tpl.show_customer_signature) else 1
        sig_tbl = document.add_table(rows=1, cols=sig_cols)
        sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER if sig_cols == 2 else WD_TABLE_ALIGNMENT.RIGHT
        sig_tbl.autofit = False
        _set_table_borders(sig_tbl, inside_v=(sig_cols == 2))
        _mark_cant_split(sig_tbl.rows[0])

        def _populate_company_sig(cell: object) -> None:
            _set_cell_shading(cell, "F8FAFC")
            _set_cell_margins(cell, top=90, bottom=90, left=100, right=100)
            sp0 = cell.paragraphs[0]  # type: ignore[attr-defined]
            sp0.paragraph_format.space_after = Pt(4)
            rs0 = sp0.add_run(f"For {_clean_text(doc_data.company.name)}")
            rs0.bold = True
            rs0.font.size = Pt(9)

            if safe_assets.signature is not None:
                sp_img = cell.add_paragraph()  # type: ignore[attr-defined]
                sp_img.paragraph_format.space_after = Pt(3)
                sw_mm, sh_mm = _scaled_image_mm(safe_assets.signature, 42.0, 18.0)
                sp_img.add_run().add_picture(BytesIO(safe_assets.signature.png_bytes), width=sw_mm, height=sh_mm)
            else:
                sp_gap = cell.add_paragraph("\n")  # type: ignore[attr-defined]
                sp_gap.paragraph_format.space_after = Pt(4)

            if tpl.signatory_name:
                sp_name = cell.add_paragraph(_clean_text(tpl.signatory_name))  # type: ignore[attr-defined]
                sp_name.paragraph_format.space_after = Pt(1)
                for run in sp_name.runs:
                    run.bold = True
                    run.font.size = Pt(9)

            sp_lbl = cell.add_paragraph(_clean_text(tpl.signatory_label))  # type: ignore[attr-defined]
            sp_lbl.paragraph_format.space_after = Pt(0)
            for run in sp_lbl.runs:
                run.font.size = Pt(8.2)
                run.font.color.rgb = slate_600

        def _populate_customer_sig(cell: object) -> None:
            _set_cell_shading(cell, "F8FAFC")
            _set_cell_margins(cell, top=90, bottom=90, left=100, right=100)
            cp0 = cell.paragraphs[0]  # type: ignore[attr-defined]
            cp0.paragraph_format.space_after = Pt(4)
            cust_label = _clean_text(doc_data.customer.business_name or doc_data.customer.name)
            rc0 = cp0.add_run(f"For {cust_label}")
            rc0.bold = True
            rc0.font.size = Pt(9)
            cp_gap = cell.add_paragraph("\n")  # type: ignore[attr-defined]
            cp_gap.paragraph_format.space_after = Pt(6)
            cp_lbl = cell.add_paragraph(_clean_text(tpl.customer_signatory_label))  # type: ignore[attr-defined]
            cp_lbl.paragraph_format.space_after = Pt(0)
            for run in cp_lbl.runs:
                run.font.size = Pt(8.2)
                run.font.color.rgb = slate_600

        if sig_cols == 2:
            half_w = usable_w_mm / 2.0
            sig_tbl.rows[0].cells[0].width = Mm(half_w)
            sig_tbl.rows[0].cells[1].width = Mm(half_w)
            _populate_customer_sig(sig_tbl.rows[0].cells[0])
            _populate_company_sig(sig_tbl.rows[0].cells[1])
        elif tpl.show_customer_signature:
            sig_tbl.rows[0].cells[0].width = Mm(70.0)
            _populate_customer_sig(sig_tbl.rows[0].cells[0])
        else:
            sig_tbl.rows[0].cells[0].width = Mm(70.0)
            _populate_company_sig(sig_tbl.rows[0].cells[0])

    out = BytesIO()
    document.save(out)
    return out.getvalue()
