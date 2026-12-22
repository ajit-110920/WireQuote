"""Pydantic schemas for Milestone 4.3 Intelligent Catalogue Matching."""

from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


ConfidenceLevel = Literal["high", "medium", "low"]
MatchStatus = Literal["matched", "ambiguous", "unmatched"]
UnitCompatibility = Literal["exact", "compatible", "mismatch", "unknown"]
DetectedIntent = Literal["material", "service", "combined", "unknown"]


class CatalogueMatchQueryItem(BaseModel):
    """Single contractor line-item or scope requirement to match against active catalogues."""

    model_config = ConfigDict(extra="forbid")

    query_index: int = Field(default=0, ge=0, le=99)
    raw_text: str = Field(min_length=1, max_length=1000)
    quantity: Decimal | None = Field(default=None, ge=Decimal("0"))
    unit: str | None = Field(default=None, max_length=32)
    preferred_item_type: Literal["any", "material", "service"] = "any"
    preferred_brand: str | None = Field(default=None, max_length=100)

    @field_validator("raw_text")
    @classmethod
    def _clean_raw_text(cls, value: str) -> str:
        cleaned = value.replace("\x00", "").strip()
        if not cleaned:
            raise ValueError("Requirement text cannot be blank.")
        return cleaned

    @field_validator("unit", "preferred_brand")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CatalogueMatchRequest(BaseModel):
    """Batch request for intelligent matching against company materials & services."""

    model_config = ConfigDict(extra="forbid")

    items: list[CatalogueMatchQueryItem] = Field(min_length=1, max_length=50)
    use_semantic: bool = True
    include_historical_context: bool = True
    max_candidates: int = Field(default=5, ge=1, le=15)


class CatalogueReindexRequest(BaseModel):
    """Trigger incremental or full batched indexing of active company catalogue embeddings."""

    model_config = ConfigDict(extra="forbid")

    batch_limit: int = Field(default=100, ge=1, le=200)
    force_all: bool = False


class CatalogueMatchCandidate(BaseModel):
    """Single ranked company catalogue candidate (strictly excluding purchase/cost prices)."""

    model_config = ConfigDict(extra="forbid")

    item_id: UUID
    item_type: Literal["material", "service"]
    code: str | None = None
    name: str
    brand: str | None = None
    model_number: str | None = None
    specifications: str | None = None
    description: str | None = None
    category_name: str | None = None
    unit_id: UUID | None = None
    unit_name: str | None = None
    unit_symbol: str | None = None
    hsn_sac_code: str | None = None
    selling_price: Decimal
    gst_rate: Decimal
    is_active: bool = True
    score: float = Field(ge=0.0, le=1.0)
    confidence_level: ConfidenceLevel
    matched_signals: list[str] = Field(default_factory=list)
    explanation: str
    matched_specs: list[str] = Field(default_factory=list)
    conflicting_specs: list[str] = Field(default_factory=list)
    unit_compatibility: UnitCompatibility = "unknown"
    unit_warning: str | None = None
    historical_hints: list[str] = Field(default_factory=list)


class HistoricalSupportNote(BaseModel):
    """Approved, active historical citation supporting terminology matching (never overrides pricing)."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    document_title: str
    document_date: str | None = None
    source_reference: str | None = None
    source_locator: str
    excerpt: str
    review_status: Literal["approved"] = "approved"


class CatalogueMatchItemResult(BaseModel):
    """Structured matching outcome for one input requirement."""

    model_config = ConfigDict(extra="forbid")

    query_index: int
    raw_text: str
    detected_intent: DetectedIntent
    parsed_unit: str | None = None
    parsed_specs: dict[str, Any] = Field(default_factory=dict)
    match_status: MatchStatus
    confidence_level: Literal["high", "medium", "low", "none"]
    requires_confirmation: bool
    primary_candidate: CatalogueMatchCandidate | None = None
    alternatives: list[CatalogueMatchCandidate] = Field(default_factory=list)
    combined_notice: str | None = None
    historical_evidence: list[HistoricalSupportNote] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    explanation: str


class CatalogueMatchBatchResponse(BaseModel):
    """Consolidated response across all batch requirement lines."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    total_queries: int
    matched_count: int
    ambiguous_count: int
    unmatched_count: int
    deterministic_resolved_count: int
    semantic_search_used: bool
    semantic_notice: str | None = None
    historical_context_used: bool
    ai_requests_made: int = 0
    catalogue_items_indexed: int = 0
    latency_ms: float
    results: list[CatalogueMatchItemResult] = Field(default_factory=list)


class CatalogueMatchStatusResponse(BaseModel):
    """Active catalogue index coverage & AI fallback readiness status."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    active_materials_count: int
    active_services_count: int
    total_active_catalogue_items: int
    indexed_embeddings_count: int
    stale_or_unindexed_count: int
    embedding_config_version: str
    ai_enabled: bool
    ai_available: bool


class CatalogueReindexResponse(BaseModel):
    """Result of explicit batched catalogue embedding sync."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    scanned_items: int
    indexed_count: int
    remaining_unindexed: int
    ai_requests_made: int
    notice: str | None = None
