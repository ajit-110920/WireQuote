"""Shared quotation document data preparation, formatting, and secure asset normalization."""

import base64
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
from io import BytesIO
from pathlib import Path
import re
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError

from app.schemas.quotation_document import (
    DocumentBrandingAssets,
    DocumentCompanyInfo,
    DocumentCustomerInfo,
    DocumentLineItem,
    DocumentPaymentSummaryItem,
    DocumentSectionInfo,
    NormalizedDocumentImage,
    QuotationDocumentData,
    QuotationDocumentPreviewResponse,
    QuotationDocumentTemplateResponse,
)

DOCUMENT_GENERATOR_VERSION = "3.6.0"
from app.services.amount_in_words import amount_in_words
from app.services.supabase_rest import SupabaseRestClient

MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_DIMENSION = 4000
MAX_IMAGE_PIXELS = 16_000_000
_ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}

_COMPANY_LOGO_PATH_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"/logo/[A-Za-z0-9._-]+$"
)

# Restrict Pillow against decompression bombs cleanly
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_CURRENCY_SYMBOLS: dict[str, str] = {
    "INR": "\u20b9",
    "USD": "$",
    "EUR": "\u20ac",
    "GBP": "\u00a3",
    "JPY": "\u00a5",
}


def format_indian_grouped_number(value: Decimal | str | int, decimals: int = 2) -> str:
    """Format a decimal using Indian lakh/crore digit grouping (12,34,567.89)."""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return str(value)

    sign = "-" if dec < 0 else ""
    abs_val = abs(dec)
    quant = Decimal("1") if decimals == 0 else Decimal(f"1.{'0' * decimals}")
    quantized = abs_val.quantize(quant, rounding=ROUND_HALF_UP)
    raw = f"{quantized:.{decimals}f}"
    int_part, _, frac_part = raw.partition(".")

    if len(int_part) <= 3:
        grouped = int_part
    else:
        last_three = int_part[-3:]
        head = int_part[:-3]
        chunks: list[str] = []
        while len(head) > 2:
            chunks.append(head[-2:])
            head = head[:-2]
        if head:
            chunks.append(head)
        grouped = ",".join(reversed(chunks)) + "," + last_three

    if decimals == 0:
        return f"{sign}{grouped}"
    return f"{sign}{grouped}.{frac_part}"


def format_western_grouped_number(value: Decimal | str | int, decimals: int = 2) -> str:
    """Format a decimal using international thousands grouping (1,234,567.89)."""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return str(value)
    quant = Decimal("1") if decimals == 0 else Decimal(f"1.{'0' * decimals}")
    quantized = dec.quantize(quant, rounding=ROUND_HALF_UP)
    return f"{quantized:,.{decimals}f}"


def format_currency_value(
    value: Decimal | str | int,
    currency_code: str = "INR",
    *,
    prefer_symbol: bool = True,
) -> str:
    """Format money consistently across PDF, DOCX, and preview outputs."""
    code = (currency_code or "INR").strip().upper() or "INR"
    decimals = 0 if code == "JPY" else 2
    grouped = (
        format_indian_grouped_number(value, decimals=decimals)
        if code == "INR"
        else format_western_grouped_number(value, decimals=decimals)
    )
    if prefer_symbol and code in _CURRENCY_SYMBOLS:
        symbol = _CURRENCY_SYMBOLS[code]
        return f"{symbol}{grouped}"
    return f"{code} {grouped}"


def format_quantity_value(value: Decimal | str | int) -> str:
    """Trim unnecessary trailing zeroes from fractional quantities cleanly."""
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return str(value)
    normalized = f"{dec.quantize(Decimal('0.001'), rounding=ROUND_HALF_UP):f}"
    if "." in normalized:
        normalized = normalized.rstrip("0").rstrip(".")
    return normalized


def resolve_document_amount_mode(doc: QuotationDocumentData) -> tuple[bool, str, str]:
    """Return (is_pretax_line_mode, amount_col_label, section_sub_suffix) consistently."""
    is_pretax_line_mode = (not doc.template.show_gst_column) and (doc.gst_pricing_mode == "exclusive")
    has_tax = doc.tax_amount > Decimal("0.00") or any(it.gst_rate > Decimal("0.00") for it in doc.items)
    if not has_tax:
        return is_pretax_line_mode, "Amount", ""
    if is_pretax_line_mode:
        return True, "Amount (Excl. Tax)", " (Excl. Tax)"
    return False, "Amount (Incl. Tax)", " (Incl. Tax)"


def format_hidden_column_disclosures(
    item: DocumentLineItem,
    doc: QuotationDocumentData,
    *,
    prefer_symbol: bool = True,
) -> list[str]:
    """Return concise inline disclosures so hiding Disc./GST columns never misleads readers."""
    notes: list[str] = []
    if not doc.template.show_discount_column and item.line_item_discount > Decimal("0.00"):
        disc_amt = format_currency_value(
            item.line_item_discount, doc.currency_code, prefer_symbol=prefer_symbol
        )
        if item.discount_type == "percentage" and item.discount_value > Decimal("0.00"):
            notes.append(f"Discount: {item.discount_value.normalize():f}% (-{disc_amt})")
        else:
            notes.append(f"Discount: -{disc_amt}")

    if not doc.template.show_gst_column and (
        doc.tax_amount > Decimal("0.00")
        or item.gst_rate > Decimal("0.00")
        or item.tax_treatment != "taxable"
    ):
        if item.tax_treatment in ("exempt", "non_taxable"):
            notes.append("Tax: Non-taxable")
        elif item.tax_treatment == "zero_rated" or item.gst_rate == Decimal("0.00"):
            notes.append("GST: 0%")
        elif doc.gst_pricing_mode == "inclusive":
            notes.append(f"GST: {item.gst_rate.normalize():f}% incl.")
        else:
            notes.append(f"GST: {item.gst_rate.normalize():f}% extra")
    return notes


def format_quote_discount_allocation_note(
    doc: QuotationDocumentData,
    *,
    prefer_symbol: bool = True,
) -> str | None:
    """Return a customer-readable explanation of quotation-level discount allocation.

    Printed in PDF, DOCX, and document previews whenever a quotation-level discount
    is present so readers understand how line amounts reconcile to the Taxable Value
    without double-discounting.
    """
    if doc.quote_discount_amount <= Decimal("0.00"):
        return None
    formatted_amt = format_currency_value(
        doc.quote_discount_amount, doc.currency_code, prefer_symbol=prefer_symbol
    )
    if doc.discount_type == "percentage" and doc.discount_value > Decimal("0.00"):
        disc_desc = f"{doc.discount_value.normalize():f}% ({formatted_amt})"
    else:
        disc_desc = formatted_amt
    if doc.gst_pricing_mode == "inclusive":
        return (
            f"Note on Quotation Discount: The quotation-level discount of {disc_desc} is "
            "allocated proportionally across line items on their GST-exclusive net value "
            "(after any item-level discounts) before GST is recomputed. It is applied once "
            "and is already reflected in Taxable Value and Grand Total."
        )
    return (
        f"Note on Quotation Discount: The quotation-level discount of {disc_desc} is "
        "allocated proportionally across line items on their net pre-tax value "
        "(after any item-level discounts) before GST is calculated. It is applied once "
        "and is already reflected in Taxable Value and Grand Total."
    )


def resolve_advance_balance_rows(
    doc: QuotationDocumentData,
    *,
    prefer_symbol: bool = True,
) -> list[tuple[str, str]]:
    """Build non-fabricated Requested Advance, Total Received & Outstanding Balance rows."""
    if not doc.template.show_advance_balance and doc.document_mode != "balance_statement":
        return []
    rows: list[tuple[str, str]] = []
    if doc.requested_advance_amount > Decimal("0.00"):
        if doc.requested_advance_type == "percentage" and doc.requested_advance_value > Decimal("0.00"):
            lbl = f"Requested Advance ({doc.requested_advance_value.normalize():f}%)"
        else:
            lbl = "Requested Advance"
        rows.append(
            (
                lbl,
                format_currency_value(
                    doc.requested_advance_amount,
                    doc.currency_code,
                    prefer_symbol=prefer_symbol,
                ),
            )
        )
    if doc.document_mode == "balance_statement" or doc.total_received > Decimal("0.00"):
        rows.append(
            (
                "Total Received",
                format_currency_value(
                    doc.total_received,
                    doc.currency_code,
                    prefer_symbol=prefer_symbol,
                ),
            )
        )
        rows.append(
            (
                "Outstanding Balance",
                format_currency_value(
                    doc.outstanding_balance,
                    doc.currency_code,
                    prefer_symbol=prefer_symbol,
                ),
            )
        )
    return rows


def sha256_hex(payload: bytes) -> str:
    """Compute lowercase hexadecimal SHA-256 digest."""
    return hashlib.sha256(payload).hexdigest()


def validate_and_normalize_branding_image(raw_bytes: bytes | None) -> NormalizedDocumentImage | None:
    """Validate image bytes/dimensions with Pillow and normalize to clean PNG bytes."""
    if not raw_bytes:
        return None
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        return None

    try:
        with Image.open(BytesIO(raw_bytes)) as opened:
            if opened.format not in _ALLOWED_IMAGE_FORMATS:
                return None
            opened.load()
            width, height = opened.size
            if width <= 0 or height <= 0 or width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
                return None
            normalized = ImageOps.exif_transpose(opened)
            mode = "RGBA" if normalized.mode in ("RGBA", "LA", "PA") else "RGB"
            converted = normalized.convert(mode)
            out_buffer = BytesIO()
            converted.save(out_buffer, format="PNG", optimize=True)
            return NormalizedDocumentImage(
                png_bytes=out_buffer.getvalue(),
                width=converted.width,
                height=converted.height,
            )
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        return None


def safe_document_filename(quotation_number: str, extension: str) -> str:
    """Return an ASCII-safe download filename without traversal or control characters."""
    cleaned_ext = re.sub(r"[^A-Za-z0-9]", "", extension).lower() or "bin"
    stem = Path(quotation_number or "quotation").name
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip(".-")
    if not safe_stem:
        safe_stem = "quotation"
    return f"{safe_stem[:80]}.{cleaned_ext}"


def build_image_data_uri(image: NormalizedDocumentImage | None) -> str | None:
    """Encode a sanitized PNG image into a safe base64 data URI for JSON preview."""
    if image is None:
        return None
    encoded = base64.b64encode(image.png_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _belongs_to_company_storage(company_id: UUID, object_path: str | None, folder: str) -> bool:
    if not object_path or ".." in object_path or "\\" in object_path or "://" in object_path:
        return False
    expected_prefix = f"{company_id}/{folder}/"
    if not object_path.startswith(expected_prefix):
        return False
    if folder == "logo":
        return bool(_COMPANY_LOGO_PATH_RE.fullmatch(object_path))
    return True


def resolve_template_for_quotation(
    templates: list[dict[str, Any]],
    *,
    requested_template_id: UUID | None,
    quotation_template_id: str | None,
) -> QuotationDocumentTemplateResponse:
    """Select an active company template deterministically or raise clear errors."""
    parsed = [QuotationDocumentTemplateResponse.model_validate(row) for row in templates]
    active = [tpl for tpl in parsed if tpl.is_active]

    if requested_template_id is not None:
        for tpl in parsed:
            if tpl.id == requested_template_id:
                if not tpl.is_active:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Selected document template is archived.",
                    )
                return tpl
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requested document template not found in the active company.",
        )

    if quotation_template_id:
        for tpl in active:
            if str(tpl.id) == str(quotation_template_id):
                return tpl

    for tpl in active:
        if tpl.is_default:
            return tpl

    if active:
        return active[0]

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No active document templates found for this company.",
    )


def _dec2(value: Any, default: str = "0.00") -> Decimal:
    """Parse and quantize monetary/rate values cleanly to 2 decimal places."""
    raw = default if value is None else value
    return Decimal(str(raw)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec3(value: Any, default: str = "0.000") -> Decimal:
    """Parse quantity cleanly to 3 decimal places."""
    raw = default if value is None else value
    return Decimal(str(raw)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def assemble_quotation_document_data(
    *,
    company_row: dict[str, Any],
    quotation_row: dict[str, Any],
    template: QuotationDocumentTemplateResponse,
) -> QuotationDocumentData:
    """Build validated shared customer-facing QuotationDocumentData from DB snapshots."""
    currency_code = str(quotation_row.get("currency_code") or company_row.get("currency_code") or "INR").upper()
    grand_total = _dec2(quotation_row["grand_total"])
    words = amount_in_words(grand_total, currency_code)

    payment_terms = quotation_row.get("payment_terms") or template.default_payment_terms
    terms_and_conditions = (
        quotation_row.get("terms_and_conditions")
        or template.default_terms_and_conditions
        or company_row.get("terms_and_conditions")
    )
    customer_notes = quotation_row.get("customer_notes") or template.default_customer_notes

    sections = [
        DocumentSectionInfo(
            id=UUID(str(sec["id"])),
            title=sec["title"],
            description=sec.get("description"),
            sort_order=int(sec.get("sort_order", 0)),
        )
        for sec in quotation_row.get("sections", [])
    ]

    raw_items = quotation_row.get("items", [])
    items = [
        DocumentLineItem(
            serial_number=idx,
            id=UUID(str(item["id"])),
            section_id=UUID(str(item["section_id"])) if item.get("section_id") else None,
            item_type=item["item_type"],
            item_code=item.get("item_code"),
            name=item["name"],
            description=item.get("description"),
            hsn_sac_code=item.get("hsn_sac_code"),
            unit_name=item["unit_name"],
            unit_symbol=item.get("unit_symbol"),
            quantity=_dec3(item["quantity"]),
            unit_price=_dec2(item["unit_price"]),
            discount_type=item.get("discount_type") or "none",
            discount_value=_dec2(item.get("discount_value", "0.00")),
            tax_treatment=item.get("tax_treatment") or "taxable",
            gst_rate=_dec2(item.get("gst_rate", "0.00")),
            line_gross=_dec2(item["line_gross"]),
            line_item_discount=_dec2(item["line_item_discount"]),
            line_net_amount=_dec2(item["line_net_amount"]),
            line_quote_discount=_dec2(item["line_quote_discount"]),
            line_taxable_amount=_dec2(item["line_taxable_amount"]),
            line_tax_amount=_dec2(item["line_tax_amount"]),
            line_total=_dec2(item["line_total"]),
        )
        for idx, item in enumerate(raw_items, start=1)
    ]

    company_info = DocumentCompanyInfo(
        id=UUID(str(company_row["id"])),
        name=company_row["name"],
        email=company_row.get("email"),
        phone=company_row.get("phone"),
        address=company_row.get("address"),
        website=company_row.get("website"),
        tax_id=company_row.get("tax_id"),
    )

    customer_info = DocumentCustomerInfo(
        id=UUID(str(quotation_row["customer_id"])),
        customer_type=quotation_row.get("customer_type_snapshot") or "individual",
        name=quotation_row["customer_name_snapshot"],
        business_name=quotation_row.get("customer_business_name_snapshot"),
        contact_person=quotation_row.get("customer_contact_person_snapshot"),
        email=quotation_row.get("customer_email_snapshot"),
        phone=quotation_row.get("customer_phone_snapshot"),
        billing_address=quotation_row.get("customer_billing_address_snapshot"),
        site_address=quotation_row.get("customer_site_address_snapshot"),
        city=quotation_row.get("customer_city_snapshot"),
        state=quotation_row.get("customer_state_snapshot"),
        postal_code=quotation_row.get("customer_postal_code_snapshot"),
        country=quotation_row.get("customer_country_snapshot"),
        tax_id=quotation_row.get("customer_tax_id_snapshot"),
    )

    quote_status = str(quotation_row.get("status") or "draft")
    req_adv_amount = _dec2(quotation_row.get("requested_advance_amount", "0.00"))
    tot_received = _dec2(quotation_row.get("total_received", "0.00"))
    out_balance = _dec2(quotation_row.get("outstanding_balance", grand_total))
    finalized_at_raw = quotation_row.get("finalized_at")
    return QuotationDocumentData(
        quotation_id=UUID(str(quotation_row["id"])),
        quotation_number=quotation_row["quotation_number"],
        financial_year=quotation_row.get("financial_year"),
        status=quote_status,
        is_active=bool(quotation_row.get("is_active", True)),
        is_draft=(quote_status == "draft"),
        is_finalized=bool(quotation_row.get("is_finalized", False)),
        finalized_at=(
            datetime.fromisoformat(str(finalized_at_raw).replace("Z", "+00:00"))
            if finalized_at_raw
            else None
        ),
        document_mode="draft_live",
        version=int(quotation_row.get("version", 1)),
        revision_number=int(quotation_row.get("revision_number", 1)),
        title=quotation_row["title"],
        project_name=quotation_row.get("project_name"),
        reference_number=quotation_row.get("reference_number"),
        quotation_date=date.fromisoformat(str(quotation_row["quotation_date"])),
        validity_date=(
            date.fromisoformat(str(quotation_row["validity_date"]))
            if quotation_row.get("validity_date")
            else None
        ),
        currency_code=currency_code,
        company_state=quotation_row.get("company_state"),
        place_of_supply_state=quotation_row.get("place_of_supply_state"),
        gst_pricing_mode=str(quotation_row.get("gst_pricing_mode") or "exclusive"),
        tax_mode=str(quotation_row.get("tax_mode") or "auto"),
        resolved_tax_supply=str(quotation_row.get("resolved_tax_supply") or "unassigned"),
        discount_type=str(quotation_row.get("discount_type") or "none"),
        discount_value=_dec2(quotation_row.get("discount_value", "0.00")),
        gross_subtotal=_dec2(quotation_row["gross_subtotal"]),
        item_discount_total=_dec2(quotation_row["item_discount_total"]),
        net_before_quote_discount=_dec2(quotation_row["net_before_quote_discount"]),
        quote_discount_amount=_dec2(quotation_row["quote_discount_amount"]),
        taxable_amount=_dec2(quotation_row["taxable_amount"]),
        tax_amount=_dec2(quotation_row["tax_amount"]),
        cgst_amount=_dec2(quotation_row["cgst_amount"]),
        sgst_amount=_dec2(quotation_row["sgst_amount"]),
        igst_amount=_dec2(quotation_row["igst_amount"]),
        grand_total=grand_total,
        requested_advance_type=str(quotation_row.get("requested_advance_type") or "none"),
        requested_advance_value=_dec2(quotation_row.get("requested_advance_value", "0.00")),
        requested_advance_amount=req_adv_amount,
        total_received=tot_received,
        outstanding_balance=out_balance,
        payments=[],
        amount_in_words=words,
        payment_terms=payment_terms,
        terms_and_conditions=terms_and_conditions,
        customer_notes=customer_notes,
        company=company_info,
        customer=customer_info,
        sections=sections,
        items=items,
        template=template,
    )


async def load_company_branding_assets(
    *,
    supabase: SupabaseRestClient,
    company_id: UUID,
    company_logo_path: str | None,
    template: QuotationDocumentTemplateResponse,
    access_token: str,
) -> DocumentBrandingAssets:
    """Fetch and sanitize private company logo, letterhead & signature images via user JWT."""
    logo: NormalizedDocumentImage | None = None
    letterhead: NormalizedDocumentImage | None = None
    signature: NormalizedDocumentImage | None = None

    if template.use_company_logo and _belongs_to_company_storage(company_id, company_logo_path, "logo"):
        raw = await supabase.download_storage_object(
            company_logo_path,  # type: ignore[arg-type]
            access_token,
            max_bytes=MAX_IMAGE_BYTES,
        )
        logo = validate_and_normalize_branding_image(raw)

    if _belongs_to_company_storage(company_id, template.letterhead_path, "letterhead"):
        raw = await supabase.download_storage_object(
            template.letterhead_path,  # type: ignore[arg-type]
            access_token,
            max_bytes=MAX_IMAGE_BYTES,
        )
        letterhead = validate_and_normalize_branding_image(raw)

    if _belongs_to_company_storage(company_id, template.signature_path, "signature"):
        raw = await supabase.download_storage_object(
            template.signature_path,  # type: ignore[arg-type]
            access_token,
            max_bytes=MAX_IMAGE_BYTES,
        )
        signature = validate_and_normalize_branding_image(raw)

    return DocumentBrandingAssets(logo=logo, letterhead=letterhead, signature=signature)


async def prepare_quotation_document(
    *,
    supabase: SupabaseRestClient,
    company_id: UUID,
    quotation_id: UUID,
    access_token: str,
    requested_template_id: UUID | None = None,
) -> tuple[QuotationDocumentData, DocumentBrandingAssets]:
    """Load quotation snapshot (no internal notes/costs), template, and branding assets."""
    quotation_row = await supabase.get_quotation_detail(
        company_id=company_id,
        quotation_id=quotation_id,
        access_token=access_token,
        include_internal_notes=False,
    )
    if not quotation_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found in the active company.",
        )

    if quotation_row.get("is_finalized"):
        if requested_template_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Issued quotations are immutable and cannot switch preview templates; create a revision instead.",
            )
        snapshot_row = await supabase.get_quotation_document_snapshot(
            company_id=company_id,
            quotation_id=quotation_id,
            access_token=access_token,
        )
        if snapshot_row and isinstance(snapshot_row.get("snapshot_payload"), dict):
            frozen_doc = QuotationDocumentData.model_validate(snapshot_row["snapshot_payload"])
            frozen_doc = frozen_doc.model_copy(update={"document_mode": "finalized_snapshot"})
            comp_snap = snapshot_row.get("company_snapshot") or {}
            assets = await load_company_branding_assets(
                supabase=supabase,
                company_id=company_id,
                company_logo_path=comp_snap.get("logo_path") if isinstance(comp_snap, dict) else None,
                template=frozen_doc.template,
                access_token=access_token,
            )
            return frozen_doc, assets

    company_row = await supabase.get_company(company_id=company_id, access_token=access_token)
    if not company_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active company not found.",
        )

    templates = await supabase.list_quotation_document_templates(
        company_id=company_id,
        access_token=access_token,
    )
    template = resolve_template_for_quotation(
        templates,
        requested_template_id=requested_template_id,
        quotation_template_id=quotation_row.get("template_id"),
    )

    doc_data = assemble_quotation_document_data(
        company_row=company_row,
        quotation_row=quotation_row,
        template=template,
    )
    assets = await load_company_branding_assets(
        supabase=supabase,
        company_id=company_id,
        company_logo_path=company_row.get("logo_path"),
        template=template,
        access_token=access_token,
    )
    return doc_data, assets


async def prepare_quotation_balance_statement(
    *,
    supabase: SupabaseRestClient,
    company_id: UUID,
    quotation_id: UUID,
    access_token: str,
) -> tuple[QuotationDocumentData, DocumentBrandingAssets]:
    """Build a separate Current Balance & Payment Statement without modifying the issued document."""
    quotation_row = await supabase.get_quotation_detail(
        company_id=company_id,
        quotation_id=quotation_id,
        access_token=access_token,
        include_internal_notes=False,
    )
    if not quotation_row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found in the active company.",
        )

    base_doc, assets = await prepare_quotation_document(
        supabase=supabase,
        company_id=company_id,
        quotation_id=quotation_id,
        access_token=access_token,
        requested_template_id=None,
    )

    payment_rows = await supabase.list_quotation_payments(
        company_id=company_id,
        quotation_id=quotation_id,
        access_token=access_token,
        include_notes=False,
    )
    safe_payments = [
        DocumentPaymentSummaryItem(
            entry_type=str(row["entry_type"]),
            payment_date=date.fromisoformat(str(row["payment_date"])),
            payment_category=str(row["payment_category"]),
            payment_method=str(row["payment_method"]),
            amount=_dec2(row["amount"]),
            reversed_payment_id=(
                UUID(str(row["reversed_payment_id"]))
                if row.get("reversed_payment_id")
                else None
            ),
        )
        for row in payment_rows
    ]
    statement_doc = base_doc.model_copy(
        update={
            "document_mode": "balance_statement",
            "total_received": _dec2(quotation_row.get("total_received", "0.00")),
            "outstanding_balance": _dec2(
                quotation_row.get("outstanding_balance", base_doc.grand_total)
            ),
            "payments": safe_payments,
        }
    )
    return statement_doc, assets


def build_document_preview_response(
    document: QuotationDocumentData,
    assets: DocumentBrandingAssets,
) -> QuotationDocumentPreviewResponse:
    """Create structured JSON preview response from prepared document and sanitized images."""
    return QuotationDocumentPreviewResponse(
        document=document,
        has_logo=assets.logo is not None,
        has_letterhead=assets.letterhead is not None,
        has_signature=assets.signature is not None,
        logo_data_uri=build_image_data_uri(assets.logo),
        letterhead_data_uri=build_image_data_uri(assets.letterhead),
        signature_data_uri=build_image_data_uri(assets.signature),
    )
