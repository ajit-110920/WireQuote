"""Pydantic schemas for Milestone 3.5 quotation document templates, data & preview."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalogue_common import clean_optional_text

DocumentLayoutKey = Literal["classic_contractor", "modern_professional", "detailed_boq"]
DocumentPaperSize = Literal["A4", "LETTER"]

_HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_LETTERHEAD_PATH_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"/letterhead/[A-Za-z0-9._-]+$"
)
_SIGNATURE_PATH_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"/signature/[A-Za-z0-9._-]+$"
)


def _validate_hex_color(value: str, field_label: str) -> str:
    cleaned = value.strip().upper()
    if not _HEX_COLOR_RE.fullmatch(cleaned):
        raise ValueError(f"{field_label} must be a valid 6-digit hex color such as #1E293B.")
    return cleaned


def _validate_margin_mm(value: object, *, minimum: Decimal, maximum: Decimal, label: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{label} is required.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{label} must be a valid number.") from exc
    if not dec.is_finite():
        raise ValueError(f"{label} must be finite.")
    quantized = dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized < minimum or quantized > maximum:
        raise ValueError(f"{label} must be between {minimum} and {maximum} mm.")
    return quantized


def validate_template_storage_path(
    value: str | None,
    *,
    folder: Literal["letterhead", "signature"],
) -> str | None:
    """Validate optional private Supabase storage object path inside company-assets."""
    cleaned = clean_optional_text(value)
    if cleaned is None:
        return None
    if ".." in cleaned or "\\" in cleaned or "://" in cleaned:
        raise ValueError(f"Invalid {folder} asset path.")
    pattern = _LETTERHEAD_PATH_RE if folder == "letterhead" else _SIGNATURE_PATH_RE
    if not pattern.fullmatch(cleaned):
        raise ValueError(
            f"{folder.capitalize()} asset path must follow <company_id>/{folder}/<filename> format."
        )
    return cleaned


class QuotationDocumentTemplateResponse(BaseModel):
    """Persisted quotation document template record."""

    id: UUID
    company_id: UUID
    name: str
    layout_key: DocumentLayoutKey
    description: str | None = None
    is_default: bool
    is_active: bool
    template_version: int
    document_title: str
    paper_size: DocumentPaperSize
    primary_color: str
    accent_color: str
    margin_top_mm: Decimal
    margin_bottom_mm: Decimal
    margin_left_mm: Decimal
    margin_right_mm: Decimal
    use_company_logo: bool
    letterhead_path: str | None = None
    signature_path: str | None = None
    header_text: str | None = None
    footer_text: str | None = None
    signatory_label: str
    signatory_name: str | None = None
    show_customer_signature: bool = False
    customer_signatory_label: str = "Customer Acceptance / Signature"
    show_company_address: bool
    show_company_gstin: bool
    show_company_contact: bool
    show_hsn_sac: bool
    show_item_code: bool
    show_item_description: bool
    show_discount_column: bool
    show_gst_column: bool
    show_gst_breakup: bool
    show_amount_in_words: bool
    show_payment_terms: bool
    show_terms_and_conditions: bool
    show_customer_notes: bool
    show_signature_block: bool
    show_page_numbers: bool
    show_draft_watermark: bool
    show_advance_balance: bool = True
    default_payment_terms: str | None = None
    default_terms_and_conditions: str | None = None
    default_customer_notes: str | None = None
    created_by: UUID
    updated_by: UUID
    created_at: datetime
    updated_at: datetime


class QuotationTemplateListResponse(BaseModel):
    """List response for company quotation document templates."""

    items: list[QuotationDocumentTemplateResponse]
    total: int


class QuotationDocumentTemplateCreateRequest(BaseModel):
    """Payload to create a company quotation document template (owner/admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    layout_key: DocumentLayoutKey = "classic_contractor"
    description: str | None = Field(default=None, max_length=500)
    document_title: str = Field(default="QUOTATION", min_length=1, max_length=80)
    paper_size: DocumentPaperSize = "A4"
    primary_color: str = "#1E293B"
    accent_color: str = "#B45309"
    margin_top_mm: Decimal = Decimal("16.0")
    margin_bottom_mm: Decimal = Decimal("16.0")
    margin_left_mm: Decimal = Decimal("14.0")
    margin_right_mm: Decimal = Decimal("14.0")
    use_company_logo: bool = True
    letterhead_path: str | None = Field(default=None, max_length=255)
    signature_path: str | None = Field(default=None, max_length=255)
    header_text: str | None = Field(default=None, max_length=500)
    footer_text: str | None = Field(default=None, max_length=500)
    signatory_label: str = Field(default="Authorized Signatory", min_length=1, max_length=120)
    signatory_name: str | None = Field(default=None, max_length=120)
    show_customer_signature: bool = False
    customer_signatory_label: str = Field(default="Customer Acceptance / Signature", min_length=1, max_length=120)
    show_company_address: bool = True
    show_company_gstin: bool = True
    show_company_contact: bool = True
    show_hsn_sac: bool = True
    show_item_code: bool = True
    show_item_description: bool = True
    show_discount_column: bool = True
    show_gst_column: bool = True
    show_gst_breakup: bool = True
    show_amount_in_words: bool = True
    show_payment_terms: bool = True
    show_terms_and_conditions: bool = True
    show_customer_notes: bool = True
    show_signature_block: bool = True
    show_page_numbers: bool = True
    show_draft_watermark: bool = True
    show_advance_balance: bool = True
    default_payment_terms: str | None = Field(default=None, max_length=2000)
    default_terms_and_conditions: str | None = Field(default=None, max_length=5000)
    default_customer_notes: str | None = Field(default=None, max_length=5000)

    @field_validator("name", "document_title", "signatory_label", "customer_signatory_label")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator(
        "description",
        "header_text",
        "footer_text",
        "signatory_name",
        "default_payment_terms",
        "default_terms_and_conditions",
        "default_customer_notes",
    )
    @classmethod
    def normalize_optional(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("primary_color")
    @classmethod
    def validate_primary_color(cls, value: str) -> str:
        return _validate_hex_color(value, "Primary color")

    @field_validator("accent_color")
    @classmethod
    def validate_accent_color(cls, value: str) -> str:
        return _validate_hex_color(value, "Accent color")

    @field_validator("margin_top_mm")
    @classmethod
    def validate_top_margin(cls, value: object) -> Decimal:
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("40.0"), label="Top margin")

    @field_validator("margin_bottom_mm")
    @classmethod
    def validate_bottom_margin(cls, value: object) -> Decimal:
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("40.0"), label="Bottom margin")

    @field_validator("margin_left_mm")
    @classmethod
    def validate_left_margin(cls, value: object) -> Decimal:
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("35.0"), label="Left margin")

    @field_validator("margin_right_mm")
    @classmethod
    def validate_right_margin(cls, value: object) -> Decimal:
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("35.0"), label="Right margin")

    @field_validator("letterhead_path")
    @classmethod
    def validate_letterhead(cls, value: str | None) -> str | None:
        return validate_template_storage_path(value, folder="letterhead")

    @field_validator("signature_path")
    @classmethod
    def validate_signature(cls, value: str | None) -> str | None:
        return validate_template_storage_path(value, folder="signature")


class QuotationDocumentTemplateUpdateRequest(BaseModel):
    """Partial update payload for a company quotation document template (owner/admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    layout_key: DocumentLayoutKey | None = None
    description: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None
    document_title: str | None = Field(default=None, min_length=1, max_length=80)
    paper_size: DocumentPaperSize | None = None
    primary_color: str | None = None
    accent_color: str | None = None
    margin_top_mm: Decimal | None = None
    margin_bottom_mm: Decimal | None = None
    margin_left_mm: Decimal | None = None
    margin_right_mm: Decimal | None = None
    use_company_logo: bool | None = None
    letterhead_path: str | None = Field(default=None, max_length=255)
    signature_path: str | None = Field(default=None, max_length=255)
    header_text: str | None = Field(default=None, max_length=500)
    footer_text: str | None = Field(default=None, max_length=500)
    signatory_label: str | None = Field(default=None, min_length=1, max_length=120)
    signatory_name: str | None = Field(default=None, max_length=120)
    show_customer_signature: bool | None = None
    customer_signatory_label: str | None = Field(default=None, min_length=1, max_length=120)
    show_company_address: bool | None = None
    show_company_gstin: bool | None = None
    show_company_contact: bool | None = None
    show_hsn_sac: bool | None = None
    show_item_code: bool | None = None
    show_item_description: bool | None = None
    show_discount_column: bool | None = None
    show_gst_column: bool | None = None
    show_gst_breakup: bool | None = None
    show_amount_in_words: bool | None = None
    show_payment_terms: bool | None = None
    show_terms_and_conditions: bool | None = None
    show_customer_notes: bool | None = None
    show_signature_block: bool | None = None
    show_page_numbers: bool | None = None
    show_draft_watermark: bool | None = None
    show_advance_balance: bool | None = None
    default_payment_terms: str | None = Field(default=None, max_length=2000)
    default_terms_and_conditions: str | None = Field(default=None, max_length=5000)
    default_customer_notes: str | None = Field(default=None, max_length=5000)

    @field_validator("name", "document_title", "signatory_label", "customer_signatory_label")
    @classmethod
    def validate_required_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator(
        "description",
        "header_text",
        "footer_text",
        "signatory_name",
        "default_payment_terms",
        "default_terms_and_conditions",
        "default_customer_notes",
    )
    @classmethod
    def normalize_optional(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("primary_color")
    @classmethod
    def validate_primary_color(cls, value: str | None) -> str | None:
        return None if value is None else _validate_hex_color(value, "Primary color")

    @field_validator("accent_color")
    @classmethod
    def validate_accent_color(cls, value: str | None) -> str | None:
        return None if value is None else _validate_hex_color(value, "Accent color")

    @field_validator("margin_top_mm")
    @classmethod
    def validate_top_margin(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("40.0"), label="Top margin")

    @field_validator("margin_bottom_mm")
    @classmethod
    def validate_bottom_margin(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("40.0"), label="Bottom margin")

    @field_validator("margin_left_mm")
    @classmethod
    def validate_left_margin(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("35.0"), label="Left margin")

    @field_validator("margin_right_mm")
    @classmethod
    def validate_right_margin(cls, value: object) -> Decimal | None:
        if value is None:
            return None
        return _validate_margin_mm(value, minimum=Decimal("8.0"), maximum=Decimal("35.0"), label="Right margin")

    @field_validator("letterhead_path")
    @classmethod
    def validate_letterhead(cls, value: str | None) -> str | None:
        return validate_template_storage_path(value, folder="letterhead")

    @field_validator("signature_path")
    @classmethod
    def validate_signature(cls, value: str | None) -> str | None:
        return validate_template_storage_path(value, folder="signature")


class AssignQuotationTemplateRequest(BaseModel):
    """Assign an active company template to an existing draft quotation."""

    model_config = ConfigDict(extra="forbid")

    template_id: UUID
    expected_version: int = Field(ge=1)


class DocumentCompanyInfo(BaseModel):
    """Sanitized company branding fields rendered into documents."""

    id: UUID
    name: str
    email: str | None = None
    phone: str | None = None
    address: str | None = None
    website: str | None = None
    tax_id: str | None = None


class DocumentCustomerInfo(BaseModel):
    """Historical customer snapshot rendered into documents."""

    id: UUID
    customer_type: str
    name: str
    business_name: str | None = None
    contact_person: str | None = None
    email: str | None = None
    phone: str | None = None
    billing_address: str | None = None
    site_address: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None
    tax_id: str | None = None


class DocumentSectionInfo(BaseModel):
    """Quotation section header."""

    id: UUID
    title: str
    description: str | None = None
    sort_order: int


class DocumentLineItem(BaseModel):
    """Customer-facing quotation line item (never contains confidential cost fields)."""

    serial_number: int
    id: UUID
    section_id: UUID | None = None
    item_type: str
    item_code: str | None = None
    name: str
    description: str | None = None
    hsn_sac_code: str | None = None
    unit_name: str
    unit_symbol: str | None = None
    quantity: Decimal
    unit_price: Decimal
    discount_type: str
    discount_value: Decimal
    tax_treatment: str
    gst_rate: Decimal
    line_gross: Decimal
    line_item_discount: Decimal
    line_net_amount: Decimal
    line_quote_discount: Decimal
    line_taxable_amount: Decimal
    line_tax_amount: Decimal
    line_total: Decimal


class DocumentPaymentSummaryItem(BaseModel):
    """Customer-safe payment receipt summary entry (no confidential internal notes)."""

    entry_type: str
    payment_date: date
    payment_category: str
    payment_method: str
    amount: Decimal
    reversed_payment_id: UUID | None = None


class QuotationSnapshotSummaryResponse(BaseModel):
    """Metadata and SHA-256 verification hashes for an immutable finalized quotation snapshot."""

    id: UUID
    quotation_id: UUID
    quotation_version: int
    revision_number: int
    quotation_number: str
    document_generator_version: str
    pdf_sha256: str
    pdf_size_bytes: int
    docx_sha256: str
    docx_size_bytes: int
    finalized_at: datetime
    finalized_by: UUID


class QuotationDocumentData(BaseModel):
    """Validated shared document data consumed identically by PDF, DOCX & Preview."""

    quotation_id: UUID
    quotation_number: str
    financial_year: str | None = None
    status: str
    is_active: bool
    is_draft: bool
    is_finalized: bool = False
    finalized_at: datetime | None = None
    document_mode: Literal["draft_live", "finalized_snapshot", "balance_statement"] = "draft_live"
    version: int
    revision_number: int
    title: str
    project_name: str | None = None
    reference_number: str | None = None
    quotation_date: date
    validity_date: date | None = None
    currency_code: str
    company_state: str | None = None
    place_of_supply_state: str | None = None
    gst_pricing_mode: str
    tax_mode: str
    resolved_tax_supply: str
    discount_type: str
    discount_value: Decimal
    gross_subtotal: Decimal
    item_discount_total: Decimal
    net_before_quote_discount: Decimal
    quote_discount_amount: Decimal
    taxable_amount: Decimal
    tax_amount: Decimal
    cgst_amount: Decimal
    sgst_amount: Decimal
    igst_amount: Decimal
    grand_total: Decimal
    requested_advance_type: str = "none"
    requested_advance_value: Decimal = Decimal("0.00")
    requested_advance_amount: Decimal = Decimal("0.00")
    total_received: Decimal = Decimal("0.00")
    outstanding_balance: Decimal = Decimal("0.00")
    payments: list[DocumentPaymentSummaryItem] = Field(default_factory=list)
    amount_in_words: str
    payment_terms: str | None = None
    terms_and_conditions: str | None = None
    customer_notes: str | None = None
    non_invoice_notice: str = "This document is a Commercial Quotation and not a Tax Invoice."
    company: DocumentCompanyInfo
    customer: DocumentCustomerInfo
    sections: list[DocumentSectionInfo]
    items: list[DocumentLineItem]
    template: QuotationDocumentTemplateResponse


class NormalizedDocumentImage(BaseModel):
    """Validated and Pillow-sanitized branding image bytes."""

    png_bytes: bytes
    width: int
    height: int


class DocumentBrandingAssets(BaseModel):
    """Validated in-memory branding images scoped to the active company."""

    logo: NormalizedDocumentImage | None = None
    letterhead: NormalizedDocumentImage | None = None
    signature: NormalizedDocumentImage | None = None


class QuotationDocumentPreviewResponse(BaseModel):
    """Structured customer-facing preview response."""

    document: QuotationDocumentData
    has_logo: bool = False
    has_letterhead: bool = False
    has_signature: bool = False
    logo_data_uri: str | None = None
    letterhead_data_uri: str | None = None
    signature_data_uri: str | None = None
