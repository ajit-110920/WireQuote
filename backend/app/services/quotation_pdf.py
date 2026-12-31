"""Authoritative ReportLab PDF renderer for WireQuote customer-facing quotations."""

from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    Image as RLImage,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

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

_FONT_REG = "WQSans"
_FONT_BOLD = "WQSansBold"
_FONT_ITALIC = "WQSansItalic"

_WINDOWS_FONT_SETS = [
    (
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/ariali.ttf",
    ),
    (
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/segoeuii.ttf",
    ),
]

_LINUX_FONT_SETS = [
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
    ),
    (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
    ),
    (
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf",
    ),
]


@dataclass(frozen=True)
class _FontProfile:
    regular: str
    bold: str
    italic: str
    supports_rupee_symbol: bool


_CACHED_FONT_PROFILE: _FontProfile | None = None


def _resolve_fonts() -> _FontProfile:
    """Register Unicode TrueType fonts supporting ₹ when available, cleanly once per process."""
    global _CACHED_FONT_PROFILE  # noqa: PLW0603
    if _CACHED_FONT_PROFILE is not None:
        return _CACHED_FONT_PROFILE

    registered = set(pdfmetrics.getRegisteredFontNames())
    if {_FONT_REG, _FONT_BOLD, _FONT_ITALIC}.issubset(registered):
        _CACHED_FONT_PROFILE = _FontProfile(_FONT_REG, _FONT_BOLD, _FONT_ITALIC, True)
        return _CACHED_FONT_PROFILE

    candidates = _WINDOWS_FONT_SETS + _LINUX_FONT_SETS
    for reg_path, bold_path, italic_path in candidates:
        if not os.path.exists(reg_path):
            continue
        try:
            reg_font = TTFont(_FONT_REG, reg_path)
            has_inr = ord("\u20b9") in reg_font.face.charToGlyph
            if not has_inr:
                continue
            pdfmetrics.registerFont(reg_font)
            bold_actual = bold_path if os.path.exists(bold_path) else reg_path
            italic_actual = italic_path if os.path.exists(italic_path) else reg_path
            pdfmetrics.registerFont(TTFont(_FONT_BOLD, bold_actual))
            pdfmetrics.registerFont(TTFont(_FONT_ITALIC, italic_actual))
            _CACHED_FONT_PROFILE = _FontProfile(_FONT_REG, _FONT_BOLD, _FONT_ITALIC, True)
            return _CACHED_FONT_PROFILE
        except Exception:
            continue

    # Guaranteed fallback bundled with ReportLab (Vera) if OS lacks ₹ TTF fonts
    rl_fonts_dir = Path(pdfmetrics.__file__).resolve().parents[1] / "fonts"
    vera_reg = rl_fonts_dir / "Vera.ttf"
    vera_bd = rl_fonts_dir / "VeraBd.ttf"
    vera_it = rl_fonts_dir / "VeraIt.ttf"
    if vera_reg.exists():
        try:
            pdfmetrics.registerFont(TTFont("WQVera", str(vera_reg)))
            pdfmetrics.registerFont(TTFont("WQVeraBold", str(vera_bd if vera_bd.exists() else vera_reg)))
            pdfmetrics.registerFont(TTFont("WQVeraItalic", str(vera_it if vera_it.exists() else vera_reg)))
            _CACHED_FONT_PROFILE = _FontProfile("WQVera", "WQVeraBold", "WQVeraItalic", False)
            return _CACHED_FONT_PROFILE
        except Exception:
            pass

    _CACHED_FONT_PROFILE = _FontProfile("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)
    return _CACHED_FONT_PROFILE


def _esc(value: str | None) -> str:
    return escape((value or "").replace("\r\n", "\n").replace("\r", "\n"))


def _esc_br(value: str | None) -> str:
    return _esc(value).replace("\n", "<br/>")


def _hex_to_color(hex_str: str, fallback: str) -> colors.Color:
    try:
        return colors.HexColor(hex_str)
    except Exception:
        return colors.HexColor(fallback)


def _rl_image(img: NormalizedDocumentImage, max_width: float, max_height: float) -> RLImage:
    scale = min(max_width / max(img.width, 1), max_height / max(img.height, 1), 1.0)
    return RLImage(
        BytesIO(img.png_bytes),
        width=img.width * scale,
        height=img.height * scale,
    )


class _NumberedCanvas(canvas.Canvas):
    """Canvas writing accurate page X of Y footers, disclaimers, and draft watermark cleanly."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._footer_text: str | None = kwargs.pop("footer_text", None)
        self._non_invoice_notice: str = kwargs.pop("non_invoice_notice", "")
        self._show_page_numbers: bool = kwargs.pop("show_page_numbers", True)
        self._show_draft_watermark: bool = kwargs.pop("show_draft_watermark", False)
        self._quote_number: str = kwargs.pop("quote_number", "")
        self._font_reg: str = kwargs.pop("font_reg", "Helvetica")
        self._font_bold: str = kwargs.pop("font_bold", "Helvetica-Bold")
        self._margin_left: float = kwargs.pop("margin_left", 14 * mm)
        self._margin_right: float = kwargs.pop("margin_right", 14 * mm)
        self._margin_bottom: float = kwargs.pop("margin_bottom", 14 * mm)
        self._saved_page_states: list[dict[str, Any]] = []
        super().__init__(*args, **kwargs)

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        page_w, page_h = self._pagesize
        self.saveState()

        if self._show_draft_watermark:
            self.saveState()
            self.setFillColor(colors.Color(0.58, 0.64, 0.72, alpha=0.11))
            self.setFont(self._font_bold, 58)
            self.translate(page_w / 2.0, page_h / 2.0)
            self.rotate(36)
            self.drawCentredString(0, 0, "DRAFT QUOTATION")
            self.restoreState()

        # Subtle bottom rule & 2-line footer copy inside bottom margin safe area (never truncate legal notice)
        rule_y = max(self._margin_bottom - 3.5 * mm, 8.5 * mm)
        self.setStrokeColor(colors.HexColor("#CBD5E1"))
        self.setLineWidth(0.5)
        self.line(self._margin_left, rule_y + 2.5 * mm, page_w - self._margin_right, rule_y + 2.5 * mm)

        self.setFont(self._font_reg, 7.0)
        self.setFillColor(colors.HexColor("#475569"))

        footer_copy = (self._footer_text or "").strip()
        if len(footer_copy) > 88:
            footer_copy = footer_copy[:85] + "..."
        if footer_copy:
            self.drawString(self._margin_left, rule_y - 0.8 * mm, footer_copy)
        elif self._non_invoice_notice:
            self.drawString(self._margin_left, rule_y - 0.8 * mm, self._non_invoice_notice)

        if self._show_page_numbers:
            right_label = f"{self._quote_number}  |  Page {self._pageNumber} of {total_pages}"
            self.drawRightString(page_w - self._margin_right, rule_y - 0.8 * mm, right_label)

        if footer_copy and self._non_invoice_notice:
            self.setFont(self._font_reg, 6.4)
            self.setFillColor(colors.HexColor("#64748B"))
            self.drawString(self._margin_left, rule_y - 3.6 * mm, self._non_invoice_notice)

        self.restoreState()


def _format_customer_block(doc: QuotationDocumentData) -> list[str]:
    cust = doc.customer
    is_classic = doc.template.layout_key == "classic_contractor"
    lines: list[str] = []
    if cust.business_name:
        biz = cust.business_name.strip()
        if is_classic and not biz.lower().startswith("m/s"):
            biz = f"M/s. {biz}"
        lines.append(f"<b>{_esc(biz)}</b>")
        if cust.name and cust.name != cust.business_name:
            lines.append(f"Attn: {_esc(cust.name)}")
    else:
        lines.append(f"<b>{_esc(cust.name)}</b>")
    if cust.contact_person and cust.contact_person != cust.name:
        lines.append(f"Contact: {_esc(cust.contact_person)}")

    addr_parts = [p for p in [cust.billing_address, cust.city, cust.state, cust.postal_code, cust.country] if p]
    if addr_parts:
        lines.append(_esc(", ".join(addr_parts)))
    if cust.site_address and cust.site_address != cust.billing_address:
        lines.append(f"<b>Site:</b> {_esc(cust.site_address)}")
    contact_bits = [b for b in [cust.phone, cust.email] if b]
    if contact_bits:
        lines.append(_esc(" | ".join(contact_bits)))
    if cust.tax_id:
        lines.append(f"<b>GSTIN/Tax ID:</b> {_esc(cust.tax_id)}")
    return lines


def _format_company_lines(doc: QuotationDocumentData) -> list[str]:
    tpl = doc.template
    comp = doc.company
    lines: list[str] = []
    if tpl.show_company_address and comp.address:
        lines.append(_esc_br(comp.address))
    if tpl.show_company_contact:
        contact = [b for b in [comp.phone, comp.email, comp.website] if b]
        if contact:
            lines.append(_esc(" | ".join(contact)))
    if tpl.show_company_gstin and comp.tax_id:
        lines.append(f"<b>GSTIN:</b> {_esc(comp.tax_id)}")
    return lines


def _format_discount_cell(item: DocumentLineItem, currency_code: str, prefer_symbol: bool) -> str:
    if item.discount_type == "percentage" and item.discount_value > 0:
        return f"{item.discount_value.normalize():f}%<br/><font size='6.4' color='#64748B'>-{format_currency_value(item.line_item_discount, currency_code, prefer_symbol=prefer_symbol)}</font>"
    if item.discount_type == "fixed" and item.line_item_discount > 0:
        return format_currency_value(item.line_item_discount, currency_code, prefer_symbol=prefer_symbol)
    return "—"


def _format_gst_cell(item: DocumentLineItem, resolved_supply: str) -> str:
    if item.tax_treatment == "non_taxable":
        return "Non-tax"
    if item.tax_treatment == "zero_rated" or item.gst_rate == Decimal("0.00"):
        return "0%"
    rate_str = f"{item.gst_rate.normalize():f}%"
    if resolved_supply == "cgst_sgst":
        half = (item.gst_rate / Decimal("2")).quantize(Decimal("0.01"))
        return f"{rate_str}<br/><font size='6.5' color='#64748B'>{half.normalize():f}%+{half.normalize():f}%</font>"
    if resolved_supply == "igst":
        return f"{rate_str}<br/><font size='6.5' color='#64748B'>IGST</font>"
    return rate_str


def render_quotation_pdf(
    doc: QuotationDocumentData,
    assets: DocumentBrandingAssets | None = None,
) -> bytes:
    """Render a multi-page branded quotation PDF from shared validated QuotationDocumentData."""
    safe_assets = assets or DocumentBrandingAssets()
    fonts = _resolve_fonts()
    prefer_symbol = fonts.supports_rupee_symbol
    tpl = doc.template

    pagesize = LETTER if tpl.paper_size == "LETTER" else A4
    page_w, _page_h = pagesize
    m_left = float(tpl.margin_left_mm) * mm
    m_right = float(tpl.margin_right_mm) * mm
    m_top = float(tpl.margin_top_mm) * mm
    m_bottom = max(float(tpl.margin_bottom_mm) * mm, 14 * mm)
    usable_w = page_w - m_left - m_right

    primary_col = _hex_to_color(tpl.primary_color, "#1E293B")
    accent_col = _hex_to_color(tpl.accent_color, "#B45309")
    slate_900 = colors.HexColor("#0F172A")
    slate_700 = colors.HexColor("#334155")
    slate_500 = colors.HexColor("#64748B")
    border_col = colors.HexColor("#CBD5E1")
    soft_bg = colors.HexColor("#F8FAFC")

    # Styles
    s_company_name = ParagraphStyle(
        "WQCompanyName",
        fontName=fonts.bold,
        fontSize=15 if tpl.layout_key == "classic_contractor" else 14,
        leading=18,
        textColor=colors.white if tpl.layout_key == "modern_professional" and not safe_assets.letterhead else primary_col,
    )
    s_company_meta = ParagraphStyle(
        "WQCompanyMeta",
        fontName=fonts.regular,
        fontSize=8.2,
        leading=11.2,
        textColor=colors.HexColor("#E2E8F0") if tpl.layout_key == "modern_professional" and not safe_assets.letterhead else slate_700,
    )
    s_doc_title = ParagraphStyle(
        "WQDocTitle",
        fontName=fonts.bold,
        fontSize=14,
        leading=17,
        alignment=TA_RIGHT,
        textColor=colors.white if tpl.layout_key == "modern_professional" and not safe_assets.letterhead else accent_col,
    )
    s_doc_sub = ParagraphStyle(
        "WQDocSub",
        fontName=fonts.bold,
        fontSize=9,
        leading=12,
        alignment=TA_RIGHT,
        textColor=colors.HexColor("#FCD34D") if tpl.layout_key == "modern_professional" and not safe_assets.letterhead else slate_900,
    )
    s_box_hdr = ParagraphStyle(
        "WQBoxHdr",
        fontName=fonts.bold,
        fontSize=8.2,
        leading=10.5,
        textColor=colors.white if tpl.layout_key != "modern_professional" else primary_col,
    )
    s_body = ParagraphStyle(
        "WQBody",
        fontName=fonts.regular,
        fontSize=8.2,
        leading=11.4,
        textColor=slate_900,
        wordWrap="LTR",
        splitLongWords=1,
    )
    s_body_small = ParagraphStyle(
        "WQBodySmall",
        fontName=fonts.regular,
        fontSize=7.7,
        leading=10.5,
        textColor=slate_700,
        wordWrap="LTR",
        splitLongWords=1,
    )
    s_section_title = ParagraphStyle(
        "WQSectionTitle",
        fontName=fonts.bold,
        fontSize=8.7,
        leading=11.5,
        textColor=primary_col,
        wordWrap="LTR",
        splitLongWords=1,
    )
    s_tbl_hdr = ParagraphStyle(
        "WQTblHdr",
        fontName=fonts.bold,
        fontSize=7.8,
        leading=10.0,
        textColor=colors.white,
        alignment=TA_LEFT,
    )
    s_tbl_hdr_r = ParagraphStyle("WQTblHdrR", parent=s_tbl_hdr, alignment=TA_RIGHT)
    s_tbl_hdr_c = ParagraphStyle("WQTblHdrC", parent=s_tbl_hdr, alignment=TA_CENTER)
    s_cell = ParagraphStyle(
        "WQCell",
        fontName=fonts.regular,
        fontSize=7.9,
        leading=10.4,
        textColor=slate_900,
        wordWrap="LTR",
        splitLongWords=1,
    )
    s_cell_r = ParagraphStyle("WQCellR", parent=s_cell, alignment=TA_RIGHT)
    s_cell_c = ParagraphStyle("WQCellC", parent=s_cell, alignment=TA_CENTER)
    s_cell_code = ParagraphStyle(
        "WQCellCode",
        parent=s_cell,
        fontSize=7.1,
        leading=9.6,
        splitLongWords=0,
    )
    s_cell_hsn = ParagraphStyle(
        "WQCellHsn",
        parent=s_cell_c,
        fontSize=7.1,
        leading=9.6,
        splitLongWords=0,
    )
    s_total_lbl = ParagraphStyle("WQTotalLbl", fontName=fonts.regular, fontSize=8.4, leading=11.5, textColor=slate_700)
    s_total_val = ParagraphStyle("WQTotalVal", fontName=fonts.regular, fontSize=8.4, leading=11.5, textColor=slate_900, alignment=TA_RIGHT)
    s_grand_lbl = ParagraphStyle("WQGrandLbl", fontName=fonts.bold, fontSize=10.0, leading=13.0, textColor=colors.white if tpl.layout_key != "classic_contractor" else primary_col)
    s_grand_val = ParagraphStyle("WQGrandVal", fontName=fonts.bold, fontSize=10.0, leading=13.0, textColor=colors.white if tpl.layout_key != "classic_contractor" else accent_col, alignment=TA_RIGHT)
    s_notes_hdr = ParagraphStyle("WQNotesHdr", fontName=fonts.bold, fontSize=8.6, leading=11.5, textColor=primary_col)

    story: list[Any] = []

    # 1. Optional Letterhead Image Banner
    if safe_assets.letterhead is not None:
        lh_img = _rl_image(safe_assets.letterhead, max_width=usable_w, max_height=34 * mm)
        lh_tbl = Table([[lh_img]], colWidths=[usable_w])
        lh_tbl.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(lh_tbl)

    # 2. Company Branding + Document Title Header
    comp_bits = [Paragraph(_esc(doc.company.name), s_company_name)]
    meta_lines = _format_company_lines(doc)
    if meta_lines:
        comp_bits.append(Paragraph("<br/>".join(meta_lines), s_company_meta))
    if tpl.header_text:
        comp_bits.append(Paragraph(f"<i>{_esc(tpl.header_text)}</i>", s_company_meta))

    doc_heading = (
        "QUOTATION PAYMENT & BALANCE STATEMENT"
        if doc.document_mode == "balance_statement"
        else tpl.document_title
    )
    right_bits = [Paragraph(_esc(doc_heading), s_doc_title)]
    status_tag = f"{doc.quotation_number}  (Rev {doc.revision_number})"
    if doc.is_draft:
        status_tag += "  [DRAFT]"
    elif not doc.is_active:
        status_tag += "  [ARCHIVED]"
    elif doc.document_mode == "balance_statement":
        status_tag += f"  [ISSUED · BALANCE SUMMARY]"
    elif doc.status != "draft":
        status_tag += f"  [{doc.status.upper()}]"
    right_bits.append(Paragraph(_esc(status_tag), s_doc_sub))
    right_bits.append(
        Paragraph(
            f"Template: {_esc(tpl.name)} v{tpl.template_version}",
            ParagraphStyle("WQTplTag", parent=s_company_meta, alignment=TA_RIGHT, fontSize=7.2),
        )
    )

    if tpl.use_company_logo and safe_assets.logo is not None:
        logo_flow = _rl_image(safe_assets.logo, max_width=28 * mm, max_height=18 * mm)
        logo_col_w = max(logo_flow.drawWidth + 4 * mm, 24 * mm)
        right_col_w = 54 * mm
        mid_col_w = usable_w - logo_col_w - right_col_w
        hdr_tbl = Table([[logo_flow, comp_bits, right_bits]], colWidths=[logo_col_w, mid_col_w, right_col_w])
        hdr_valign = "MIDDLE"
    else:
        right_col_w = 58 * mm
        hdr_tbl = Table([[comp_bits, right_bits]], colWidths=[usable_w - right_col_w, right_col_w])
        hdr_valign = "TOP"

    hdr_style_cmds: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), hdr_valign),
        ("TOPPADDING", (0, 0), (-1, -1), 6 if tpl.layout_key == "modern_professional" else 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6 if tpl.layout_key == "modern_professional" else 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 10 if tpl.layout_key == "modern_professional" else 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10 if tpl.layout_key == "modern_professional" else 2),
    ]
    if tpl.layout_key == "modern_professional" and not safe_assets.letterhead:
        hdr_style_cmds.extend([
            ("BACKGROUND", (0, 0), (-1, -1), primary_col),
            ("LINEBELOW", (0, 0), (-1, -1), 3, accent_col),
        ])
    else:
        hdr_style_cmds.append(("LINEBELOW", (0, 0), (-1, -1), 1.8, accent_col))

    hdr_tbl.setStyle(TableStyle(hdr_style_cmds))
    story.append(hdr_tbl)
    story.append(Spacer(1, 3.0 * mm))

    # 3. Customer & Quotation Metadata Grid
    supply_label = {
        "cgst_sgst": "Intra-State (CGST + SGST)",
        "igst": "Inter-State (IGST)",
        "unassigned": "State Unspecified",
    }.get(doc.resolved_tax_supply, doc.resolved_tax_supply.upper())

    meta_rows = [
        f"<b>Quote Date:</b> {doc.quotation_date.isoformat()}",
        f"<b>Valid Until:</b> {doc.validity_date.isoformat() if doc.validity_date else 'Not specified'}",
        f"<b>Currency:</b> {_esc(doc.currency_code)} ({'Tax Incl.' if doc.gst_pricing_mode == 'inclusive' else 'Tax Excl.'})",
        f"<b>Tax Supply:</b> {_esc(supply_label)}",
    ]
    if doc.project_name:
        meta_rows.append(f"<b>Project:</b> {_esc(doc.project_name)}")
    if doc.reference_number:
        meta_rows.append(f"<b>Reference #:</b> {_esc(doc.reference_number)}")
    if doc.place_of_supply_state:
        meta_rows.append(f"<b>Place of Supply:</b> {_esc(doc.place_of_supply_state)}")

    cust_para = Paragraph("<br/>".join(_format_customer_block(doc)), s_body)
    meta_para = Paragraph("<br/>".join(meta_rows), s_body)

    half_w = (usable_w - 4 * mm) / 2.0
    if tpl.layout_key == "modern_professional":
        info_tbl = Table(
            [
                [Paragraph("PREPARED FOR", s_box_hdr), "", Paragraph("QUOTATION DETAILS", s_box_hdr)],
                [cust_para, "", meta_para],
            ],
            colWidths=[half_w, 4 * mm, half_w],
        )
        info_tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (0, 1), soft_bg),
                ("BACKGROUND", (2, 0), (2, 1), soft_bg),
                ("LINEBEFORE", (0, 0), (0, 1), 2.5, accent_col),
                ("LINEBEFORE", (2, 0), (2, 1), 2.5, primary_col),
                ("TOPPADDING", (0, 0), (-1, 0), 5),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
                ("TOPPADDING", (0, 1), (-1, 1), 2),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 6),
                ("LEFTPADDING", (0, 0), (0, 1), 8),
                ("LEFTPADDING", (2, 0), (2, 1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ])
        )
    else:
        cust_box_title = "TO / M/S." if tpl.layout_key == "classic_contractor" else "CUSTOMER &amp; SITE"
        info_tbl = Table(
            [
                [Paragraph(cust_box_title, s_box_hdr), Paragraph("QUOTATION DETAILS", s_box_hdr)],
                [cust_para, meta_para],
            ],
            colWidths=[usable_w * 0.54, usable_w * 0.46],
        )
        info_tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), primary_col),
                ("BOX", (0, 0), (-1, -1), 0.7, border_col),
                ("LINEBEFORE", (1, 0), (1, -1), 0.7, border_col),
                ("TOPPADDING", (0, 0), (-1, 0), 4),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 4),
                ("TOPPADDING", (0, 1), (-1, 1), 5),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ])
        )
    story.append(info_tbl)
    story.append(Spacer(1, 2.2 * mm))

    # Quotation Subject Strip
    subj_tbl = Table(
        [[Paragraph(f"<b>Subject:</b> {_esc(doc.title)}", s_body)]],
        colWidths=[usable_w],
    )
    subj_tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), soft_bg),
            ("LINEBEFORE", (0, 0), (0, 0), 3, accent_col),
            ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ])
    )
    story.append(subj_tbl)
    story.append(Spacer(1, 2.5 * mm))

    # 4. Line Items Table with Dynamic Visible Columns & Repeated Headers
    is_classic_compact = tpl.layout_key == "classic_contractor"
    sr_label = "No." if is_classic_compact else "Sr."
    desc_label = "Particulars" if is_classic_compact else "Description of Item / Scope"
    qty_label = "Qty." if is_classic_compact else "Qty & Unit"
    is_pretax_line_mode, amount_col_label, section_sub_suffix = resolve_document_amount_mode(doc)

    col_specs: list[tuple[str, float, ParagraphStyle]] = [(sr_label, 8.5 * mm, s_tbl_hdr_c)]
    if tpl.show_item_code:
        col_specs.append(("Code", 19.5 * mm, s_tbl_hdr))
    col_specs.append((desc_label, 0.0, s_tbl_hdr))  # flexible width
    if tpl.show_hsn_sac:
        col_specs.append(("HSN/SAC", 17.5 * mm, s_tbl_hdr_c))
    col_specs.append((qty_label, 16.0 * mm, s_tbl_hdr_r))
    col_specs.append(("Rate", 19.5 * mm, s_tbl_hdr_r))
    if tpl.show_discount_column:
        col_specs.append(("Disc.", 17.5 * mm, s_tbl_hdr_r))
    if tpl.show_gst_column:
        col_specs.append(("GST", 13.8 * mm, s_tbl_hdr_r))
    col_specs.append((amount_col_label, 24.0 * mm, s_tbl_hdr_r))

    fixed_w = sum(w for _, w, _ in col_specs if w > 0)
    desc_w = max(usable_w - fixed_w, 42 * mm)
    col_widths = [desc_w if w == 0.0 else w for _, w, _ in col_specs]
    num_cols = len(col_widths)

    header_row = [Paragraph(_esc(title), st) for title, _, st in col_specs]
    table_rows: list[list[Any]] = [header_row]
    table_style_cmds: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), primary_col),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, 0), 5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 5),
        ("TOPPADDING", (0, 1), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
    ]

    if tpl.layout_key == "detailed_boq":
        table_style_cmds.append(("GRID", (0, 0), (-1, -1), 0.45, border_col))
    elif tpl.layout_key == "classic_contractor":
        table_style_cmds.extend([
            ("BOX", (0, 0), (-1, -1), 0.7, border_col),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
            ("LINEBEFORE", (1, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
        ])
    else:
        table_style_cmds.extend([
            ("LINEBELOW", (0, 0), (-1, 0), 1.5, accent_col),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
        ])

    # Group items cleanly preserving sort_order within each section and unsectioned items first
    sections_by_id = {sec.id: sec for sec in doc.sections}
    ordered_groups: list[tuple[str | None, str | None, list[DocumentLineItem]]] = []

    unsectioned = [it for it in doc.items if it.section_id is None or it.section_id not in sections_by_id]
    if unsectioned:
        ordered_groups.append((None, None, unsectioned))
    for sec in doc.sections:
        sec_items = [it for it in doc.items if it.section_id == sec.id]
        if sec_items:
            ordered_groups.append((sec.title, sec.description, sec_items))

    if not ordered_groups:
        row_cells = [Paragraph("No line items added to this quotation.", s_cell)] + [""] * (num_cols - 1)
        table_rows.append(row_cells)
        table_style_cmds.append(("SPAN", (0, 1), (-1, 1)))
    else:
        named_section_count = sum(1 for title, _, _ in ordered_groups if title)
        data_row_toggle = 0
        for sec_title, sec_desc, sec_items in ordered_groups:
            if sec_title:
                sec_html = _esc(sec_title)
                if sec_desc:
                    sec_html += f"<br/><font size='7.2' color='#475569'>{_esc(sec_desc)}</font>"
                r_idx = len(table_rows)
                table_rows.append([Paragraph(sec_html, s_section_title)] + [""] * (num_cols - 1))
                table_style_cmds.extend([
                    ("SPAN", (0, r_idx), (-1, r_idx)),
                    ("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#F1F5F9")),
                    ("LINEBEFORE", (0, r_idx), (0, r_idx), 2.5, accent_col),
                    ("TOPPADDING", (0, r_idx), (-1, r_idx), 4),
                    ("BOTTOMPADDING", (0, r_idx), (-1, r_idx), 4),
                ])

            for item in sec_items:
                r_idx = len(table_rows)
                desc_html = f"<b>{_esc(item.name)}</b>"
                if tpl.show_item_description and item.description:
                    desc_html += f"<br/><font size='7.3' color='#475569'>{_esc_br(item.description)}</font>"
                disclosures = format_hidden_column_disclosures(item, doc, prefer_symbol=prefer_symbol)
                if disclosures:
                    desc_html += f"<br/><font size='6.8' color='#64748B'>{_esc(' · '.join(disclosures))}</font>"

                unit_txt = item.unit_symbol or item.unit_name
                qty_html = f"{format_quantity_value(item.quantity)}<br/><font size='6.8' color='#64748B'>{_esc(unit_txt)}</font>"
                displayed_amt = item.line_net_amount if is_pretax_line_mode else item.line_total

                row: list[Any] = [Paragraph(str(item.serial_number), s_cell_c)]
                if tpl.show_item_code:
                    row.append(Paragraph(_esc(item.item_code or "—"), s_cell_code))
                row.append(Paragraph(desc_html, s_cell))
                if tpl.show_hsn_sac:
                    row.append(Paragraph(_esc(item.hsn_sac_code or "—"), s_cell_hsn))
                row.append(Paragraph(qty_html, s_cell_r))
                row.append(Paragraph(format_currency_value(item.unit_price, doc.currency_code, prefer_symbol=prefer_symbol), s_cell_r))
                if tpl.show_discount_column:
                    row.append(Paragraph(_format_discount_cell(item, doc.currency_code, prefer_symbol), s_cell_r))
                if tpl.show_gst_column:
                    row.append(Paragraph(_format_gst_cell(item, doc.resolved_tax_supply), s_cell_r))
                row.append(Paragraph(f"<b>{format_currency_value(displayed_amt, doc.currency_code, prefer_symbol=prefer_symbol)}</b>", s_cell_r))

                table_rows.append(row)
                if data_row_toggle % 2 == 1:
                    table_style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), colors.HexColor("#FAFCFF")))
                data_row_toggle += 1

            if sec_title and named_section_count >= 2:
                sec_total = sum(
                    ((it.line_net_amount if is_pretax_line_mode else it.line_total) for it in sec_items),
                    Decimal("0.00"),
                )
                r_sub = len(table_rows)
                sub_lbl = Paragraph(
                    f"<b>Section Subtotal{section_sub_suffix} — {_esc(sec_title)}</b>",
                    s_total_val,
                )
                sub_val = Paragraph(
                    f"<b>{format_currency_value(sec_total, doc.currency_code, prefer_symbol=prefer_symbol)}</b>",
                    s_total_val,
                )
                sub_row = [sub_lbl] + [""] * max(num_cols - 2, 0) + [sub_val]
                table_rows.append(sub_row)
                table_style_cmds.extend([
                    ("SPAN", (0, r_sub), (num_cols - 2, r_sub)),
                    ("BACKGROUND", (0, r_sub), (-1, r_sub), colors.HexColor("#F8FAFC")),
                    ("LINEABOVE", (0, r_sub), (-1, r_sub), 0.5, border_col),
                    ("LINEBELOW", (0, r_sub), (-1, r_sub), 0.7, border_col),
                    ("TOPPADDING", (0, r_sub), (-1, r_sub), 3.5),
                    ("BOTTOMPADDING", (0, r_sub), (-1, r_sub), 3.5),
                ])

    boq_tbl = Table(table_rows, colWidths=col_widths, repeatRows=1, splitByRow=1)
    boq_tbl.setStyle(TableStyle(table_style_cmds))
    story.append(boq_tbl)
    story.append(Spacer(1, 3.0 * mm))

    # 5. Authoritative Financial Summary & Amount in Words
    sum_rows: list[tuple[str, str, str]] = [
        ("Gross Subtotal", format_currency_value(doc.gross_subtotal, doc.currency_code, prefer_symbol=prefer_symbol), "normal")
    ]
    if doc.item_discount_total > 0:
        sum_rows.append(("Item Discounts", f"-{format_currency_value(doc.item_discount_total, doc.currency_code, prefer_symbol=prefer_symbol)}", "normal"))
    if doc.quote_discount_amount > 0:
        sum_rows.append(("Quotation Discount", f"-{format_currency_value(doc.quote_discount_amount, doc.currency_code, prefer_symbol=prefer_symbol)}", "normal"))
    sum_rows.append(("Taxable Value", format_currency_value(doc.taxable_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))

    if tpl.show_gst_breakup:
        if doc.resolved_tax_supply == "cgst_sgst":
            sum_rows.append(("CGST", format_currency_value(doc.cgst_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))
            sum_rows.append(("SGST", format_currency_value(doc.sgst_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))
        elif doc.resolved_tax_supply == "igst":
            sum_rows.append(("IGST", format_currency_value(doc.igst_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))
        else:
            sum_rows.append(("Total GST", format_currency_value(doc.tax_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))
    else:
        sum_rows.append(("Total GST", format_currency_value(doc.tax_amount, doc.currency_code, prefer_symbol=prefer_symbol), "normal"))

    sum_rows.append(("Grand Total", format_currency_value(doc.grand_total, doc.currency_code, prefer_symbol=prefer_symbol), "grand"))
    for adv_lbl, adv_val in resolve_advance_balance_rows(doc, prefer_symbol=prefer_symbol):
        sum_rows.append((adv_lbl, adv_val, "advance"))

    summary_table_data = []
    grand_idx = 0
    for idx_row, (label, val, kind) in enumerate(sum_rows):
        if kind == "grand":
            grand_idx = idx_row
            lbl_p = Paragraph(_esc(label), s_grand_lbl)
            val_p = Paragraph(_esc(val), s_grand_val)
        elif kind == "advance":
            lbl_p = Paragraph(f"<b>{_esc(label)}</b>", s_total_lbl)
            val_p = Paragraph(f"<b>{_esc(val)}</b>", s_total_val)
        else:
            lbl_p = Paragraph(_esc(label), s_total_lbl)
            val_p = Paragraph(_esc(val), s_total_val)
        summary_table_data.append([lbl_p, val_p])

    sum_w = min(84 * mm, usable_w * 0.48)
    sum_tbl = Table(summary_table_data, colWidths=[sum_w * 0.52, sum_w * 0.48])
    sum_style_cmds: list[Any] = [
        ("BOX", (0, 0), (-1, -1), 0.7, border_col),
        ("LINEBELOW", (0, 0), (-1, -2), 0.35, colors.HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if tpl.layout_key == "classic_contractor":
        sum_style_cmds.extend([
            ("BACKGROUND", (0, grand_idx), (-1, grand_idx), soft_bg),
            ("LINEABOVE", (0, grand_idx), (-1, grand_idx), 1.2, primary_col),
        ])
    else:
        sum_style_cmds.append(("BACKGROUND", (0, grand_idx), (-1, grand_idx), primary_col))
    if grand_idx < len(summary_table_data) - 1:
        sum_style_cmds.append(("BACKGROUND", (0, grand_idx + 1), (-1, -1), colors.HexColor("#F8FAFC")))
    sum_tbl.setStyle(TableStyle(sum_style_cmds))

    words_para = (
        Paragraph(
            f"<b>Amount in Words ({_esc(doc.currency_code)}):</b><br/>{_esc(doc.amount_in_words)}",
            s_body,
        )
        if tpl.show_amount_in_words
        else Paragraph("", s_body)
    )
    spacer_col_w = 4 * mm
    left_summary_w = usable_w - sum_w - spacer_col_w
    summary_wrapper = Table([[words_para, "", sum_tbl]], colWidths=[left_summary_w, spacer_col_w, sum_w])
    summary_wrapper.setStyle(
        TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("BACKGROUND", (0, 0), (0, 0), soft_bg if tpl.show_amount_in_words else colors.white),
            ("LINEBEFORE", (0, 0), (0, 0), 2.5 if tpl.show_amount_in_words else 0, accent_col),
            ("LEFTPADDING", (0, 0), (0, 0), 7 if tpl.show_amount_in_words else 0),
            ("RIGHTPADDING", (0, 0), (0, 0), 6),
            ("TOPPADDING", (0, 0), (0, 0), 6),
            ("BOTTOMPADDING", (0, 0), (0, 0), 6),
        ])
    )
    story.append(KeepTogether([summary_wrapper]))
    discount_alloc_note = format_quote_discount_allocation_note(doc, prefer_symbol=prefer_symbol)
    if discount_alloc_note:
        story.append(Spacer(1, 1.8 * mm))
        story.append(Paragraph(_esc(discount_alloc_note), s_body_small))
    story.append(Spacer(1, 3.0 * mm))

    if doc.document_mode == "balance_statement":
        pay_rows: list[list[Any]] = [[
            Paragraph("Date", s_tbl_hdr),
            Paragraph("Entry", s_tbl_hdr),
            Paragraph("Category", s_tbl_hdr),
            Paragraph("Method", s_tbl_hdr),
            Paragraph("Amount", s_tbl_hdr_r),
        ]]
        if not doc.payments:
            pay_rows.append([Paragraph("No payments recorded yet against this quotation.", s_cell), "", "", "", ""])
            pay_span = [("SPAN", (0, 1), (-1, 1))]
        else:
            for p_entry in doc.payments:
                sign_prefix = "-" if p_entry.entry_type == "reversal" else ""
                pay_rows.append([
                    Paragraph(p_entry.payment_date.isoformat(), s_cell),
                    Paragraph(p_entry.entry_type.title(), s_cell),
                    Paragraph(p_entry.payment_category.title(), s_cell),
                    Paragraph(p_entry.payment_method.replace("_", " ").upper(), s_cell),
                    Paragraph(
                        f"{sign_prefix}{format_currency_value(p_entry.amount, doc.currency_code, prefer_symbol=prefer_symbol)}",
                        s_cell_r,
                    ),
                ])
            pay_span = []
        pay_tbl = Table(
            pay_rows,
            colWidths=[28 * mm, 24 * mm, 32 * mm, usable_w - 114 * mm, 30 * mm],
            repeatRows=1,
        )
        pay_tbl.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), primary_col),
                ("GRID", (0, 0), (-1, -1), 0.4, border_col),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                *pay_span,
            ])
        )
        story.append(Paragraph("Recorded Payment & Reversal Ledger (Confidential notes excluded)", s_notes_hdr))
        story.append(Spacer(1, 1.2 * mm))
        story.append(pay_tbl)
        story.append(Spacer(1, 3.0 * mm))

    # 6 & 7. Payment Terms, Terms & Conditions, Customer Notes & Signatory Block
    text_blocks: list[tuple[str, str]] = []
    if tpl.show_payment_terms and doc.payment_terms:
        text_blocks.append(("Payment Terms", doc.payment_terms))
    if tpl.show_customer_notes and doc.customer_notes:
        text_blocks.append(("Notes", doc.customer_notes))
    if tpl.show_terms_and_conditions and doc.terms_and_conditions:
        text_blocks.append(("Terms & Conditions", doc.terms_and_conditions))

    sig_box: Table | None = None
    sig_w = min(68 * mm, usable_w)
    if tpl.show_signature_block:
        sig_elements: list[Any] = [
            Paragraph(f"For <b>{_esc(doc.company.name)}</b>", s_body),
            Spacer(1, 1.5 * mm),
        ]
        if safe_assets.signature is not None:
            sig_elements.append(_rl_image(safe_assets.signature, max_width=40 * mm, max_height=13 * mm))
        else:
            sig_elements.append(Spacer(1, 7 * mm))
        sig_elements.append(Spacer(1, 0.8 * mm))
        if tpl.signatory_name:
            sig_elements.append(Paragraph(f"<b>{_esc(tpl.signatory_name)}</b>", s_body))
        sig_elements.append(Paragraph(_esc(tpl.signatory_label), s_body_small))

        sig_box = Table([[sig_elements]], colWidths=[sig_w])
        sig_box.setStyle(
            TableStyle([
                ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                ("BACKGROUND", (0, 0), (-1, -1), soft_bg),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ])
        )

    cust_sig_box: Table | None = None
    if tpl.show_customer_signature:
        cust_name_label = doc.customer.business_name or doc.customer.name
        cust_sig_elements: list[Any] = [
            Paragraph(f"For <b>{_esc(cust_name_label)}</b>", s_body),
            Spacer(1, 9.5 * mm),
            Paragraph(_esc(tpl.customer_signatory_label), s_body_small),
        ]
        cust_sig_box = Table([[cust_sig_elements]], colWidths=[sig_w])
        cust_sig_box.setStyle(
            TableStyle([
                ("BOX", (0, 0), (-1, -1), 0.5, border_col),
                ("BACKGROUND", (0, 0), (-1, -1), soft_bg),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ])
        )

    total_text_chars = sum(len(content) for _, content in text_blocks)
    if sig_box is not None and cust_sig_box is None and text_blocks and total_text_chars <= 950:
        left_notes_flow: list[Any] = []
        for idx, (heading, content) in enumerate(text_blocks):
            if idx > 0:
                left_notes_flow.append(Spacer(1, 2.0 * mm))
            left_notes_flow.append(Paragraph(_esc(heading), s_notes_hdr))
            left_notes_flow.append(Spacer(1, 0.5 * mm))
            left_notes_flow.append(Paragraph(_esc_br(content), s_body_small))

        gap_w = 4 * mm
        left_w = usable_w - sig_w - gap_w
        bottom_band = Table(
            [[left_notes_flow, "", sig_box]],
            colWidths=[left_w, gap_w, sig_w],
        )
        bottom_band.setStyle(
            TableStyle([
                ("VALIGN", (0, 0), (0, 0), "TOP"),
                ("VALIGN", (2, 0), (2, 0), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ])
        )
        story.append(KeepTogether([bottom_band]))
    else:
        for heading, content in text_blocks:
            lines = [line for line in content.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
            first_chunk = lines[0] if lines else ""
            story.append(
                KeepTogether([
                    Paragraph(_esc(heading), s_notes_hdr),
                    Spacer(1, 0.5 * mm),
                    Paragraph(_esc(first_chunk) if first_chunk else " ", s_body_small),
                ])
            )
            for extra_line in lines[1:]:
                if extra_line.strip():
                    story.append(Paragraph(_esc(extra_line), s_body_small))
                else:
                    story.append(Spacer(1, 1.0 * mm))
            story.append(Spacer(1, 1.5 * mm))

        if cust_sig_box is not None and sig_box is not None:
            mid_gap = max(usable_w - (2 * sig_w), 4 * mm)
            sig_row = Table([[cust_sig_box, "", sig_box]], colWidths=[sig_w, mid_gap, sig_w])
            sig_row.setStyle(
                TableStyle([
                    ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ])
            )
            story.append(KeepTogether([Spacer(1, 2.0 * mm), sig_row]))
        elif cust_sig_box is not None:
            sig_row = Table([[cust_sig_box, ""]], colWidths=[sig_w, usable_w - sig_w])
            sig_row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            story.append(KeepTogether([Spacer(1, 1.5 * mm), sig_row]))
        elif sig_box is not None:
            sig_row = Table([["", sig_box]], colWidths=[usable_w - sig_w, sig_w])
            sig_row.setStyle(
                TableStyle([
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ])
            )
            story.append(KeepTogether([Spacer(1, 1.5 * mm), sig_row]))

    buffer = BytesIO()
    pdf_doc = SimpleDocTemplate(
        buffer,
        pagesize=pagesize,
        leftMargin=m_left,
        rightMargin=m_right,
        topMargin=m_top,
        bottomMargin=m_bottom,
        title=f"{doc.quotation_number} - {doc.title}",
        author=doc.company.name,
        subject=f"Quotation {doc.quotation_number}",
    )

    def _canvas_factory(*args: Any, **kwargs: Any) -> _NumberedCanvas:
        return _NumberedCanvas(
            *args,
            footer_text=tpl.footer_text,
            non_invoice_notice=doc.non_invoice_notice,
            show_page_numbers=tpl.show_page_numbers,
            show_draft_watermark=(doc.is_draft and tpl.show_draft_watermark),
            quote_number=doc.quotation_number,
            font_reg=fonts.regular,
            font_bold=fonts.bold,
            margin_left=m_left,
            margin_right=m_right,
            margin_bottom=m_bottom,
            **kwargs,
        )

    pdf_doc.build(story, canvasmaker=_canvas_factory)
    return buffer.getvalue()
