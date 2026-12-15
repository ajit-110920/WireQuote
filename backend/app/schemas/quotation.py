"""Pydantic schemas for Milestone 3.4 quotations, sections, line items, and numbering."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.catalogue_common import (
    DECIMAL_HUNDRED,
    DECIMAL_ZERO,
    CatalogueStatusFilter,
    SortDirection,
    clean_optional_text,
    parse_strict_decimal,
)
from app.services.quotation_calculator import (
    DiscountType,
    GstPricingMode,
    ROUND_3DP,
    ResolvedTaxSupply,
    TaxMode,
    TaxTreatment,
)

QuotationStatus = Literal["draft", "sent", "approved", "rejected", "expired", "archived"]
QuotationItemType = Literal["material", "service", "custom"]
QuotationSortField = Literal["quotation_date", "quotation_number", "title", "grand_total", "updated_at"]
FinancialYearFormat = Literal["YY-YY", "YYYY-YY"]


def _parse_quantity_decimal(value: object) -> Decimal:
    if value is None or isinstance(value, bool):
        raise ValueError("Quantity is required.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Quantity must be a valid decimal number.") from exc
    if not dec.is_finite():
        raise ValueError("Quantity must be finite.")
    quantized = dec.quantize(ROUND_3DP, rounding=ROUND_HALF_UP)
    if quantized <= DECIMAL_ZERO:
        raise ValueError("Quantity must be greater than zero.")
    if quantized > Decimal("99999999.999"):
        raise ValueError("Quantity is too large.")
    return quantized


class QuotationSectionInput(BaseModel):
    """Section definition supplied in a quotation save or preview payload."""

    model_config = ConfigDict(extra="forbid")

    client_key: str | None = Field(default=None, max_length=64)
    id: UUID | None = None
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    sort_order: int = Field(default=0, ge=0, le=10000)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Section title cannot be blank.")
        return cleaned

    @field_validator("description")
    @classmethod
    def normalize_desc(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class QuotationItemInput(BaseModel):
    """Line item supplied in a quotation preview or save payload."""

    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    section_id: UUID | None = None
    section_key: str | None = Field(default=None, max_length=64)
    item_type: QuotationItemType = "custom"
    material_id: UUID | None = None
    service_id: UUID | None = None
    item_code: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    hsn_sac_code: str | None = Field(default=None, max_length=20)
    unit_name: str = Field(default="Nos", min_length=1, max_length=60)
    unit_symbol: str | None = Field(default=None, max_length=20)
    quantity: Decimal
    unit_price: Decimal
    discount_type: DiscountType = "none"
    discount_value: Decimal = Field(default=DECIMAL_ZERO)
    tax_treatment: TaxTreatment = "taxable"
    gst_rate: Decimal
    sort_order: int = Field(default=0, ge=0, le=10000)

    @field_validator("name", "unit_name")
    @classmethod
    def validate_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("item_code", "description", "hsn_sac_code", "unit_symbol", "section_key")
    @classmethod
    def normalize_opt(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("quantity", mode="before")
    @classmethod
    def parse_quantity(cls, value: object) -> Decimal:
        return _parse_quantity_decimal(value)

    @field_validator("unit_price", mode="before")
    @classmethod
    def parse_unit_price(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="unit_price",
            min_value=DECIMAL_ZERO,
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed

    @field_validator("discount_value", mode="before")
    @classmethod
    def parse_discount_value(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DECIMAL_ZERO
        parsed = parse_strict_decimal(
            value,
            field_name="discount_value",
            min_value=DECIMAL_ZERO,
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed

    @field_validator("gst_rate", mode="before")
    @classmethod
    def parse_gst_rate(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="gst_rate",
            min_value=DECIMAL_ZERO,
            max_value=DECIMAL_HUNDRED,
        )
        assert parsed is not None
        return parsed

    @model_validator(mode="after")
    def validate_source_and_tax(self) -> "QuotationItemInput":
        if self.item_type == "material":
            if self.service_id is not None:
                raise ValueError("Material items cannot reference service_id.")
        elif self.item_type == "service":
            if self.material_id is not None:
                raise ValueError("Service items cannot reference material_id.")
        elif self.material_id is not None or self.service_id is not None:
            raise ValueError("Custom items cannot reference material_id or service_id.")

        if self.tax_treatment != "taxable" and self.gst_rate != DECIMAL_ZERO:
            raise ValueError("Zero-rated and exempt items must use 0.00% GST.")
        if self.discount_type == "percentage" and self.discount_value > DECIMAL_HUNDRED:
            raise ValueError("Percentage item discount cannot exceed 100%.")
        return self


class QuotationPreviewRequest(BaseModel):
    """Authoritative server calculation preview payload."""

    model_config = ConfigDict(extra="forbid")

    company_state: str | None = Field(default=None, max_length=100)
    place_of_supply_state: str | None = Field(default=None, max_length=100)
    gst_pricing_mode: GstPricingMode = "exclusive"
    tax_mode: TaxMode = "auto"
    discount_type: DiscountType = "none"
    discount_value: Decimal = Field(default=DECIMAL_ZERO)
    items: list[QuotationItemInput] = Field(default_factory=list, max_length=500)

    @field_validator("company_state", "place_of_supply_state")
    @classmethod
    def normalize_state(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("discount_value", mode="before")
    @classmethod
    def parse_quote_discount(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DECIMAL_ZERO
        parsed = parse_strict_decimal(
            value,
            field_name="discount_value",
            min_value=DECIMAL_ZERO,
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed


class QuotationDraftSaveRequest(BaseModel):
    """Transactional draft quotation creation/update payload (client totals ignored/forbidden)."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    expected_version: int | None = Field(default=None, ge=1)
    refresh_customer_snapshot: bool = False
    title: str = Field(min_length=1, max_length=200)
    project_name: str | None = Field(default=None, max_length=200)
    reference_number: str | None = Field(default=None, max_length=100)
    quotation_date: date
    validity_date: date | None = None
    company_state: str | None = Field(default=None, max_length=100)
    place_of_supply_state: str | None = Field(default=None, max_length=100)
    gst_pricing_mode: GstPricingMode = "exclusive"
    tax_mode: TaxMode = "auto"
    discount_type: DiscountType = "none"
    discount_value: Decimal = Field(default=DECIMAL_ZERO)
    payment_terms: str | None = Field(default=None, max_length=2000)
    terms_and_conditions: str | None = Field(default=None, max_length=5000)
    customer_notes: str | None = Field(default=None, max_length=5000)
    internal_notes: str | None = Field(default=None, max_length=5000)
    sections: list[QuotationSectionInput] = Field(default_factory=list, max_length=100)
    items: list[QuotationItemInput] = Field(default_factory=list, max_length=500)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Quotation title cannot be blank.")
        return cleaned

    @field_validator(
        "project_name",
        "reference_number",
        "company_state",
        "place_of_supply_state",
        "payment_terms",
        "terms_and_conditions",
        "customer_notes",
        "internal_notes",
    )
    @classmethod
    def normalize_opt(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("discount_value", mode="before")
    @classmethod
    def parse_quote_discount(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DECIMAL_ZERO
        parsed = parse_strict_decimal(
            value,
            field_name="discount_value",
            min_value=DECIMAL_ZERO,
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed

    @model_validator(mode="after")
    def validate_dates(self) -> "QuotationDraftSaveRequest":
        if self.validity_date is not None and self.validity_date < self.quotation_date:
            raise ValueError("Validity date cannot be earlier than quotation date.")
        return self


class QuotationCalculatedLineResponse(BaseModel):
    """Calculated line result returned in previews and saved quotations."""

    line_gross: Decimal
    line_item_discount: Decimal
    line_net_amount: Decimal
    line_quote_discount: Decimal
    line_taxable_amount: Decimal
    line_tax_amount: Decimal
    line_total: Decimal


class QuotationPreviewResponse(BaseModel):
    """Authoritative preview calculation breakdown."""

    gst_pricing_mode: GstPricingMode
    tax_mode: TaxMode
    resolved_tax_supply: ResolvedTaxSupply
    discount_type: DiscountType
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
    items: list[QuotationCalculatedLineResponse]


class QuotationSectionResponse(BaseModel):
    """Saved quotation section."""

    id: UUID
    company_id: UUID
    quotation_id: UUID
    title: str
    description: str | None = None
    sort_order: int


class QuotationItemResponse(BaseModel):
    """Saved quotation line item snapshot (no internal purchase/cost fields)."""

    id: UUID
    company_id: UUID
    quotation_id: UUID
    section_id: UUID | None = None
    item_type: QuotationItemType
    material_id: UUID | None = None
    service_id: UUID | None = None
    item_code: str | None = None
    name: str
    description: str | None = None
    hsn_sac_code: str | None = None
    unit_name: str
    unit_symbol: str | None = None
    quantity: Decimal
    unit_price: Decimal
    discount_type: DiscountType
    discount_value: Decimal
    tax_treatment: TaxTreatment
    gst_rate: Decimal
    line_gross: Decimal
    line_item_discount: Decimal
    line_net_amount: Decimal
    line_quote_discount: Decimal
    line_taxable_amount: Decimal
    line_tax_amount: Decimal
    line_total: Decimal
    sort_order: int


class QuotationSummaryResponse(BaseModel):
    """Quotation header & financial summary."""

    id: UUID
    company_id: UUID
    customer_id: UUID
    quotation_number: str
    financial_year: str | None = None
    sequence_number: int
    status: QuotationStatus
    version: int
    revision_number: int
    template_id: UUID | None = None
    source_type: str
    title: str
    project_name: str | None = None
    reference_number: str | None = None
    quotation_date: date
    validity_date: date | None = None
    currency_code: str
    customer_type_snapshot: str
    customer_name_snapshot: str
    customer_business_name_snapshot: str | None = None
    customer_contact_person_snapshot: str | None = None
    customer_email_snapshot: str | None = None
    customer_phone_snapshot: str | None = None
    customer_billing_address_snapshot: str | None = None
    customer_site_address_snapshot: str | None = None
    customer_city_snapshot: str | None = None
    customer_state_snapshot: str | None = None
    customer_postal_code_snapshot: str | None = None
    customer_country_snapshot: str | None = None
    customer_tax_id_snapshot: str | None = None
    company_state: str | None = None
    place_of_supply_state: str | None = None
    gst_pricing_mode: GstPricingMode
    tax_mode: TaxMode
    resolved_tax_supply: ResolvedTaxSupply
    discount_type: DiscountType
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
    payment_terms: str | None = None
    terms_and_conditions: str | None = None
    customer_notes: str | None = None
    is_active: bool
    created_by: UUID
    updated_by: UUID
    created_at: datetime
    updated_at: datetime


class QuotationViewerDetailResponse(QuotationSummaryResponse):
    """Read-only quotation detail response for viewer role (internal_notes omitted)."""

    sections: list[QuotationSectionResponse] = Field(default_factory=list)
    items: list[QuotationItemResponse] = Field(default_factory=list)


class QuotationDetailResponse(QuotationViewerDetailResponse):
    """Full quotation response for editors (owner, admin, estimator) with internal_notes."""

    internal_notes: str | None = None


QuotationDetailItem = QuotationDetailResponse | QuotationViewerDetailResponse


class QuotationListResponse(BaseModel):
    """Paginated list of quotations."""

    items: list[QuotationSummaryResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class QuotationNumberConfigResponse(BaseModel):
    """Company quotation numbering configuration and current sequence preview."""

    company_id: UUID
    prefix: str
    separator: str
    use_financial_year: bool
    financial_year_format: FinancialYearFormat
    sequence_padding: int
    starting_number: int
    next_sequence_number: int
    next_number_preview: str


class QuotationNumberConfigUpdateRequest(BaseModel):
    """Owner/admin update payload for quotation numbering settings."""

    model_config = ConfigDict(extra="forbid")

    prefix: str = Field(min_length=1, max_length=16)
    separator: str = Field(default="-", max_length=4)
    use_financial_year: bool = True
    financial_year_format: FinancialYearFormat = "YY-YY"
    sequence_padding: int = Field(default=4, ge=2, le=8)
    starting_number: int = Field(default=1, ge=1, le=1000000)

    @field_validator("prefix")
    @classmethod
    def validate_prefix(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Quotation prefix cannot be blank.")
        return cleaned


__all__ = [
    "CatalogueStatusFilter",
    "QuotationCalculatedLineResponse",
    "QuotationDetailResponse",
    "QuotationDraftSaveRequest",
    "QuotationItemInput",
    "QuotationItemResponse",
    "QuotationItemType",
    "QuotationListResponse",
    "QuotationNumberConfigResponse",
    "QuotationNumberConfigUpdateRequest",
    "QuotationPreviewRequest",
    "QuotationPreviewResponse",
    "QuotationSectionInput",
    "QuotationSectionResponse",
    "QuotationSortField",
    "QuotationStatus",
    "QuotationSummaryResponse",
    "SortDirection",
]
