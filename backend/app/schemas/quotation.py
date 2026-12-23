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
    RequestedAdvanceType,
    ResolvedTaxSupply,
    TaxMode,
    TaxTreatment,
)

QuotationStatus = Literal["draft", "sent", "accepted", "rejected", "expired", "superseded"]
PaymentCategory = Literal["advance", "milestone", "balance", "final", "other"]
PaymentMethod = Literal["bank_transfer", "upi", "cheque", "cash", "card", "other"]
PaymentEntryType = Literal["payment", "reversal"]
QuotationItemType = Literal["material", "service", "custom"]
QuotationSortField = Literal[
    "quotation_date",
    "quotation_number",
    "title",
    "grand_total",
    "outstanding_balance",
    "updated_at",
]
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
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = Field(default=DECIMAL_ZERO)
    items: list[QuotationItemInput] = Field(default_factory=list, max_length=500)

    @field_validator("company_state", "place_of_supply_state")
    @classmethod
    def normalize_state(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("discount_value", "requested_advance_value", mode="before")
    @classmethod
    def parse_preview_decimals(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DECIMAL_ZERO
        parsed = parse_strict_decimal(
            value,
            field_name="value",
            min_value=DECIMAL_ZERO,
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed


class QuotationDraftSaveRequest(BaseModel):
    """Transactional draft quotation creation/update payload (client totals ignored/forbidden)."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID
    client_request_id: UUID | None = Field(default=None)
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
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = Field(default=DECIMAL_ZERO)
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

    @field_validator("discount_value", "requested_advance_value", mode="before")
    @classmethod
    def parse_draft_decimals(cls, value: object) -> Decimal:
        if value is None or (isinstance(value, str) and not value.strip()):
            return DECIMAL_ZERO
        parsed = parse_strict_decimal(
            value,
            field_name="value",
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
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = DECIMAL_ZERO
    requested_advance_amount: Decimal = DECIMAL_ZERO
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
    root_quotation_id: UUID | None = None
    parent_quotation_id: UUID | None = None
    is_latest_revision: bool = True
    superseded_by_quotation_id: UUID | None = None
    template_id: UUID | None = None
    template_version: int | None = None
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
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = DECIMAL_ZERO
    requested_advance_amount: Decimal = DECIMAL_ZERO
    total_received: Decimal = DECIMAL_ZERO
    outstanding_balance: Decimal = DECIMAL_ZERO
    is_finalized: bool = False
    finalized_at: datetime | None = None
    finalized_by: UUID | None = None
    sent_at: datetime | None = None
    accepted_at: datetime | None = None
    rejected_at: datetime | None = None
    expired_at: datetime | None = None
    superseded_at: datetime | None = None
    lifecycle_reason: str | None = None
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


class QuotationTransitionRequest(BaseModel):
    """Atomic quotation status transition payload (accepted, rejected, expired)."""

    model_config = ConfigDict(extra="forbid")

    target_status: Literal["accepted", "rejected", "expired"]
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class QuotationFinalizeRequest(BaseModel):
    """Payload to finalize an editable draft quotation into an immutable sent snapshot."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    template_id: UUID | None = None


class QuotationRevisionCreateRequest(BaseModel):
    """Payload to create a new editable draft revision from an issued quotation."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)


class QuotationDuplicateRequest(BaseModel):
    """Payload to duplicate a quotation into a fresh draft with a new quotation number."""

    model_config = ConfigDict(extra="forbid")

    customer_id: UUID | None = None
    title: str | None = Field(default=None, max_length=200)
    project_name: str | None = Field(default=None, max_length=200)
    reference_number: str | None = Field(default=None, max_length=100)
    refresh_catalogue_rates: bool = False

    @field_validator("title", "project_name", "reference_number")
    @classmethod
    def clean_optional(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class RecordPaymentRequest(BaseModel):
    """Authorized payment receipt payload (owner/admin only)."""

    model_config = ConfigDict(extra="forbid")

    amount: Decimal
    payment_date: date | None = None
    payment_category: PaymentCategory = "advance"
    payment_method: PaymentMethod = "bank_transfer"
    reference_number: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value: object) -> Decimal:
        parsed = parse_strict_decimal(
            value,
            field_name="amount",
            min_value=Decimal("0.01"),
            max_value=Decimal("999999999999.99"),
        )
        assert parsed is not None
        return parsed

    @field_validator("reference_number", "notes")
    @classmethod
    def clean_opt(cls, value: str | None) -> str | None:
        return clean_optional_text(value)

    @field_validator("idempotency_key")
    @classmethod
    def clean_idem(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("idempotency_key cannot be blank.")
        return cleaned


class ReversePaymentRequest(BaseModel):
    """Authorized payment reversal payload (owner/admin only)."""

    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=1, max_length=128)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("idempotency_key")
    @classmethod
    def clean_idem(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("idempotency_key cannot be blank.")
        return cleaned

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str | None) -> str | None:
        return clean_optional_text(value)


class QuotationPaymentViewerEntryResponse(BaseModel):
    """Payment ledger entry for viewer role (confidential internal payment notes omitted)."""

    id: UUID
    company_id: UUID
    quotation_id: UUID
    entry_type: PaymentEntryType
    reversed_payment_id: UUID | None = None
    amount: Decimal
    payment_date: date
    payment_category: PaymentCategory
    payment_method: PaymentMethod
    reference_number: str | None = None
    recorded_by: UUID
    created_at: datetime


class QuotationPaymentEntryResponse(QuotationPaymentViewerEntryResponse):
    """Full payment ledger entry for editors/admins."""

    notes: str | None = None


class QuotationPaymentsListResponse(BaseModel):
    """Payment ledger plus authoritative received & outstanding totals."""

    quotation_id: UUID
    grand_total: Decimal
    requested_advance_amount: Decimal
    total_received: Decimal
    outstanding_balance: Decimal
    items: list[QuotationPaymentEntryResponse | QuotationPaymentViewerEntryResponse]


class QuotationPaymentMutationResponse(BaseModel):
    """Result returned after recording or reversing a quotation payment."""

    quotation_id: UUID
    payment_id: UUID | None = None
    reversal_id: UUID | None = None
    reversed_payment_id: UUID | None = None
    total_received: Decimal
    outstanding_balance: Decimal
    idempotent_replay: bool = False


class QuotationActivityEventResponse(BaseModel):
    """Append-only quotation audit trail entry."""

    id: UUID
    company_id: UUID
    quotation_id: UUID
    event_type: str
    actor_user_id: UUID
    metadata: dict[str, object] = Field(default_factory=dict)
    created_at: datetime


class QuotationActivityListResponse(BaseModel):
    """Ordered activity history for a quotation."""

    items: list[QuotationActivityEventResponse]
    total: int


class QuotationRevisionSummaryResponse(BaseModel):
    """Revision history node inside a quotation family."""

    id: UUID
    quotation_number: str
    revision_number: int
    status: QuotationStatus
    is_latest_revision: bool
    is_finalized: bool
    is_active: bool
    grand_total: Decimal
    total_received: Decimal
    outstanding_balance: Decimal
    currency_code: str
    quotation_date: date
    created_at: datetime
    finalized_at: datetime | None = None


class QuotationRevisionsListResponse(BaseModel):
    """Revision history list for a quotation family."""

    root_quotation_id: UUID
    items: list[QuotationRevisionSummaryResponse]


class DashboardCountsResponse(BaseModel):
    total_quotations: int = 0
    draft_count: int = 0
    sent_count: int = 0
    accepted_count: int = 0
    rejected_count: int = 0
    expired_count: int = 0
    overdue_sent_count: int = 0
    superseded_count: int = 0
    archived_count: int = 0
    acceptance_rate_pct: Decimal | None = None


class DashboardCurrencyMetricResponse(BaseModel):
    currency_code: str
    quoted_count: int = 0
    quoted_value: Decimal = DECIMAL_ZERO
    draft_value: Decimal = DECIMAL_ZERO
    accepted_count: int = 0
    accepted_value: Decimal = DECIMAL_ZERO
    total_received: Decimal = DECIMAL_ZERO
    outstanding_balance: Decimal = DECIMAL_ZERO


class DashboardMonthlyTrendResponse(BaseModel):
    month: str
    currency_code: str
    quotation_count: int = 0
    accepted_count: int = 0
    quoted_value: Decimal = DECIMAL_ZERO
    accepted_value: Decimal = DECIMAL_ZERO


class DashboardRecentQuotationResponse(BaseModel):
    id: UUID
    quotation_number: str
    revision_number: int
    title: str
    customer_name: str
    status: QuotationStatus
    quotation_date: date
    validity_date: date | None = None
    currency_code: str
    grand_total: Decimal
    total_received: Decimal
    outstanding_balance: Decimal


class DashboardRecentActivityResponse(BaseModel):
    id: UUID
    quotation_id: UUID
    quotation_number: str
    event_type: str
    actor_user_id: UUID
    created_at: datetime
    metadata: dict[str, object] = Field(default_factory=dict)


class QuotationDashboardMetricsResponse(BaseModel):
    """Real multi-currency tenant-scoped quotation & payment dashboard metrics."""

    business_date: date
    counts: DashboardCountsResponse
    currency_metrics: list[DashboardCurrencyMetricResponse] = Field(default_factory=list)
    monthly_trends: list[DashboardMonthlyTrendResponse] = Field(default_factory=list)
    recent_quotations: list[DashboardRecentQuotationResponse] = Field(default_factory=list)
    recent_activity: list[DashboardRecentActivityResponse] = Field(default_factory=list)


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
