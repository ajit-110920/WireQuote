"""Pydantic schemas for Milestone 4.4 Natural Language Quotation Builder."""

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalogue_match import (
    CatalogueMatchCandidate,
    HistoricalSupportNote,
    UnitCompatibility,
)
from app.services.quotation_calculator import (
    DiscountType,
    GstPricingMode,
    RequestedAdvanceType,
    TaxMode,
    TaxTreatment,
)

RateSource = Literal["catalogue", "explicit_user_input", "manual_entry", "missing"]
ClarificationCategory = Literal[
    "missing_quantity",
    "missing_rating",
    "ambiguous_customer",
    "missing_rate",
    "supply_vs_install",
    "conflicting_tax",
    "incompatible_unit",
    "ambiguous_catalogue",
    "rate_override_review",
    "duplicate_item",
    "double_charging_risk",
]


class NLClarificationOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    option_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=240)
    value: str = Field(min_length=1, max_length=240)
    item_type: Literal["material", "service", "custom"] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class NLClarificationQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1, max_length=120)
    category: ClarificationCategory
    target_item_index: int | None = None
    prompt: str = Field(min_length=1, max_length=400)
    options: list[NLClarificationOption] = Field(default_factory=list)
    allow_custom_input: bool = True


class NLClarificationAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1, max_length=120)
    target_item_index: int | None = None
    category: ClarificationCategory
    selected_option_id: str | None = Field(default=None, max_length=120)
    answer_text: str = Field(min_length=1, max_length=400)


class NLPreservedItemInput(BaseModel):
    """Existing resolved/edited proposal line preserved when answering clarifications."""

    model_config = ConfigDict(extra="forbid")

    item_index: int = Field(ge=0, le=500)
    source_text: str = Field(min_length=1, max_length=1200)
    section_key: str | None = Field(default=None, max_length=64)
    item_type: Literal["material", "service", "custom"] = "custom"
    material_id: UUID | None = None
    service_id: UUID | None = None
    item_code: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    hsn_sac_code: str | None = Field(default=None, max_length=20)
    unit_name: str = Field(default="Nos", min_length=1, max_length=60)
    unit_symbol: str | None = Field(default=None, max_length=20)
    quantity: Decimal | None = Field(default=None, gt=Decimal("0"))
    unit_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    rate_source: RateSource = "manual_entry"
    discount_type: DiscountType = "none"
    discount_value: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    tax_treatment: TaxTreatment = "taxable"
    gst_rate: Decimal = Field(default=Decimal("18.00"), ge=Decimal("0"), le=Decimal("100"))
    confirmed: bool = True


class NLQuotationGenerateRequest(BaseModel):
    """Request to parse natural language BOQ/notes into an editable, non-persisted quotation proposal."""

    model_config = ConfigDict(extra="forbid")

    prompt_text: str = Field(min_length=3, max_length=25000)
    customer_id: UUID | None = None
    use_ai: bool = True
    use_semantic_matching: bool = True
    include_historical_context: bool = True
    preserve_items: list[NLPreservedItemInput] = Field(default_factory=list, max_length=200)
    clarification_answers: list[NLClarificationAnswer] = Field(default_factory=list, max_length=100)

    @field_validator("prompt_text")
    @classmethod
    def _clean_prompt(cls, value: str) -> str:
        cleaned = value.replace("\x00", "").strip()
        if len(cleaned) < 3:
            raise ValueError("Requirement text must be at least 3 non-whitespace characters.")
        return cleaned


class NLCustomerMatchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    name: str
    business_name: str | None = None
    city: str | None = None
    state: str | None = None
    score: float = Field(ge=0.0, le=1.0)


class NLCustomerResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mentioned_name: str | None = None
    status: Literal["resolved", "ambiguous", "unmatched", "not_mentioned"] = "not_mentioned"
    selected_customer: NLCustomerMatchCandidate | None = None
    candidates: list[NLCustomerMatchCandidate] = Field(default_factory=list)


class NLProposalSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    sort_order: int = Field(ge=0, le=10000)


class NLProposalItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_index: int
    source_text: str
    section_key: str | None = None
    item_intent: Literal["material", "service", "combined", "unknown"] = "unknown"
    item_type: Literal["material", "service", "custom"] = "custom"
    material_id: UUID | None = None
    service_id: UUID | None = None
    item_code: str | None = None
    name: str
    description: str | None = None
    hsn_sac_code: str | None = None
    unit_name: str = "Nos"
    unit_symbol: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    rate_source: RateSource = "missing"
    explicit_rate: Decimal | None = None
    catalogue_rate: Decimal | None = None
    discount_type: DiscountType = "none"
    discount_value: Decimal = Decimal("0.00")
    tax_treatment: TaxTreatment = "taxable"
    gst_rate: Decimal = Decimal("18.00")
    match_status: Literal["matched", "ambiguous", "unmatched", "preserved"] = "unmatched"
    confidence_level: Literal["high", "medium", "low", "none"] = "none"
    requires_confirmation: bool = True
    unit_compatibility: UnitCompatibility = "unknown"
    primary_candidate: CatalogueMatchCandidate | None = None
    alternatives: list[CatalogueMatchCandidate] = Field(default_factory=list)
    matched_specs: list[str] = Field(default_factory=list)
    conflicting_specs: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    historical_evidence: list[HistoricalSupportNote] = Field(default_factory=list)
    is_duplicate_of_index: int | None = None


class NLCommercialTermsProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quotation_title: str = "Electrical Works Quotation"
    project_name: str | None = None
    place_of_supply_state: str | None = None
    gst_pricing_mode: GstPricingMode = "exclusive"
    tax_mode: TaxMode = "auto"
    quote_discount_type: DiscountType = "none"
    quote_discount_value: Decimal = Decimal("0.00")
    requested_advance_type: RequestedAdvanceType = "none"
    requested_advance_value: Decimal = Decimal("0.00")
    payment_terms: str | None = None
    validity_days: int | None = Field(default=None, ge=1, le=365)
    customer_notes: str | None = None
    conflicting_instructions: list[str] = Field(default_factory=list)


class NLFinancialPreviewSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calculable_items_count: int = 0
    incomplete_items_count: int = 0
    subtotal_gross: Decimal = Decimal("0.00")
    item_discount_total: Decimal = Decimal("0.00")
    quote_discount_amount: Decimal = Decimal("0.00")
    taxable_amount: Decimal = Decimal("0.00")
    cgst_amount: Decimal = Decimal("0.00")
    sgst_amount: Decimal = Decimal("0.00")
    igst_amount: Decimal = Decimal("0.00")
    tax_amount: Decimal = Decimal("0.00")
    grand_total: Decimal = Decimal("0.00")
    requested_advance_amount: Decimal = Decimal("0.00")
    amount_in_words: str = "Rupees Zero Only"


class NLHistoricalWorkSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    document_title: str
    source_reference: str | None = None
    source_locator: str
    suggested_scope: str
    review_status: Literal["approved"] = "approved"


class NLQuotationProposalResponse(BaseModel):
    """Temporary working AI proposal for contractor review (never persisted automatically)."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    extraction_mode: Literal["ai_structured", "deterministic_fallback"]
    detected_languages: list[str] = Field(default_factory=list)
    ai_requests_made: int = 0
    ai_total_tokens: int = 0
    ai_notice: str | None = None
    historical_context_used: bool = False
    customer_resolution: NLCustomerResolution
    commercial_terms: NLCommercialTermsProposal
    sections: list[NLProposalSection] = Field(default_factory=list)
    items: list[NLProposalItem] = Field(default_factory=list)
    clarifications: list[NLClarificationQuestion] = Field(default_factory=list)
    historical_work_suggestions: list[NLHistoricalWorkSuggestion] = Field(default_factory=list)
    financial_preview: NLFinancialPreviewSummary
    warnings: list[str] = Field(default_factory=list)
    ready_to_create_draft: bool = False
    latency_ms: float = 0.0
