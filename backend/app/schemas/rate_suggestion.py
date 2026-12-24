"""Strict Pydantic schemas for Milestone 4.5 Intelligent Rate Suggestions."""

from datetime import date
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

RateItemType = Literal["material", "service", "custom", "combined"]
RateConfidenceCategory = Literal["high", "medium", "low", "insufficient_evidence"]
RateFeedbackDecision = Literal["accepted", "modified", "dismissed", "manual"]
RateEvidenceSourceType = Literal[
    "accepted_quotation",
    "issued_quotation",
    "approved_historical_doc",
]


class RateSuggestionQueryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_index: int = Field(default=0, ge=0, le=499)
    item_type: RateItemType = "material"
    catalogue_item_id: UUID | None = None
    description: str = Field(min_length=1, max_length=500)
    unit: str | None = Field(default=None, max_length=40)
    quantity: Decimal | None = Field(default=None, gt=Decimal("0"))
    currency_code: str = Field(default="INR", min_length=3, max_length=10)
    current_rate: Decimal | None = Field(default=None, ge=Decimal("0"))
    scope_confirmed: bool = True

    @field_validator("description")
    @classmethod
    def _clean_desc(cls, v: str) -> str:
        s = v.replace("\x00", "").strip()
        if not s:
            raise ValueError("description must not be blank.")
        return s

    @field_validator("currency_code")
    @classmethod
    def _upper_curr(cls, v: str) -> str:
        return v.strip().upper()


class RateSuggestionBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exclude_quotation_id: UUID | None = None
    project_type: str | None = Field(default=None, max_length=100)
    items: list[RateSuggestionQueryItem] = Field(min_length=1, max_length=500)


class RateEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: RateEvidenceSourceType
    source_id: UUID
    source_reference: str | None = None
    evidence_date: date | None = None
    description: str
    unit: str | None = None
    quantity: Decimal | None = None
    normalized_unit_rate: Decimal
    original_unit_rate: Decimal | None = None
    currency_code: str
    status_reliability_label: str
    spec_similarity: float
    recency_weight: float
    total_weight: float
    is_outlier: bool = False
    is_stale: bool = False
    notes: list[str] = Field(default_factory=list)


class RejectedEvidenceNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: str
    source_reference: str | None = None
    reason: str


class RateTrendPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_date: date
    normalized_unit_rate: Decimal
    source_type: RateEvidenceSourceType


class RateProfitabilityInfo(BaseModel):
    """Confidential profitability block — populated ONLY for owner/admin roles."""

    model_config = ConfigDict(extra="forbid")

    known_cost: Decimal
    cost_source: Literal["material_purchase_price", "service_cost_price"]
    suggested_gross_profit: Decimal | None = None
    suggested_gross_margin_pct: Decimal | None = None
    suggested_markup_pct: Decimal | None = None
    target_gross_margin_pct: Decimal | None = None
    target_margin_price: Decimal | None = None
    below_cost_warning: bool = False
    current_rate_below_cost_warning: bool = False


class RateSuggestionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_index: int
    item_type: RateItemType
    catalogue_item_id: UUID | None = None
    description: str
    currency_code: str
    normalized_unit: str | None = None
    suggested_rate: Decimal | None = None
    suggested_range_low: Decimal | None = None
    suggested_range_high: Decimal | None = None
    catalogue_rate: Decimal | None = None
    current_quotation_rate: Decimal | None = None
    historical_median: Decimal | None = None
    weighted_median: Decimal | None = None
    latest_comparable_rate: Decimal | None = None
    comparable_evidence_count: int = 0
    accepted_evidence_count: int = 0
    outlier_count: int = 0
    stale_evidence_count: int = 0
    confidence_category: RateConfidenceCategory
    evidence_oldest_date: date | None = None
    evidence_latest_date: date | None = None
    price_movement_pct: Decimal | None = None
    catalogue_vs_historical_pct: Decimal | None = None
    scope_blocked: bool = False
    requires_manual_rate: bool = False
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    evidence: list[RateEvidenceItem] = Field(default_factory=list)
    rejected_evidence: list[RejectedEvidenceNote] = Field(default_factory=list)
    trend_points: list[RateTrendPoint] = Field(default_factory=list)
    # Strictly None for estimator/viewer roles
    profitability: RateProfitabilityInfo | None = None


class RateSuggestionBatchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    total_items: int
    covered_items_count: int
    insufficient_evidence_count: int
    scope_blocked_count: int
    db_queries_executed: int
    ai_requests_made: int = 0
    latency_ms: float
    results: list[RateSuggestionResult]


class RateFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quotation_id: UUID | None = None
    item_type: RateItemType
    catalogue_item_id: UUID | None = None
    decision: RateFeedbackDecision
    suggested_rate: Decimal | None = Field(default=None, ge=Decimal("0"))
    chosen_rate: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency_code: str = Field(default="INR", min_length=3, max_length=10)
    confidence_category: RateConfidenceCategory
    evidence_count: int = Field(default=0, ge=0)


class RateFeedbackResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    status: Literal["recorded"] = "recorded"


class RateSettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    target_gross_margin_pct: Decimal | None = None
    stale_evidence_days: int = 365
    updated_at: Any | None = None


class RateSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_gross_margin_pct: Decimal | None = Field(default=None, ge=Decimal("0"), lt=Decimal("100"))
    stale_evidence_days: int = Field(default=365, ge=30, le=1825)
