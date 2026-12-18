"""Pydantic request and response contracts for Historical Document Intelligence (Milestone 4.2)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


HistoricalProcessingStatus = Literal["queued", "processing", "completed", "failed", "cancelled"]
HistoricalExtractionStatus = Literal["pending", "processing", "completed", "failed", "cancelled"]
HistoricalReviewStatus = Literal["unreviewed", "needs_correction", "approved", "rejected"]
HistoricalIndexingStatus = Literal["pending", "processing", "completed", "failed", "skipped"]
HistoricalItemCategory = Literal["material", "labour_service", "other"]
HistoricalProvenance = Literal["deterministic", "ai_extracted", "human_corrected"]


class HistoricalProcessingJobResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    company_id: UUID
    document_id: UUID
    stage: Literal["full_pipeline", "extraction_only", "indexing_only"]
    status: HistoricalProcessingStatus
    attempt_count: int = 0
    max_attempts: int = 3
    progress_pct: int = 0
    progress_message: str | None = None
    last_error_code: str | None = None
    last_error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class HistoricalDocumentSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    company_id: UUID
    title: str
    original_filename: str
    safe_filename: str
    file_extension: Literal["pdf", "docx"]
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    document_date: date | None = None
    source_reference: str | None = None
    external_ai_authorized: bool = False
    processing_status: HistoricalProcessingStatus
    extraction_status: HistoricalExtractionStatus
    review_status: HistoricalReviewStatus
    indexing_status: HistoricalIndexingStatus
    page_count: int | None = None
    ocr_used: bool = False
    ocr_status: str = "not_needed"
    extraction_confidence: Decimal | None = None
    attempt_count: int = 0
    last_error_code: str | None = None
    last_error_message: str | None = None
    reviewed_by: UUID | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None
    is_active: bool = True
    version: int = 1
    created_at: datetime
    updated_at: datetime


class HistoricalDocumentListResponse(BaseModel):
    items: list[HistoricalDocumentSummaryResponse]
    total: int
    page: int
    page_size: int


class HistoricalBulkUploadItemResult(BaseModel):
    filename: str
    status: Literal["uploaded", "duplicate", "rejected"]
    document: HistoricalDocumentSummaryResponse | None = None
    job: HistoricalProcessingJobResponse | None = None
    detail: str | None = None
    error_code: str | None = None


class HistoricalBulkUploadResponse(BaseModel):
    uploaded_count: int
    duplicate_count: int
    rejected_count: int
    results: list[HistoricalBulkUploadItemResult]


class HistoricalExtractionMetadataResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    document_id: UUID
    company_id: UUID
    extraction_method: Literal["deterministic", "hybrid_ai", "human_edited"]
    quotation_reference_raw: str | None = None
    quotation_date_raw: str | None = None
    quotation_date_normalized: date | None = None
    currency_raw: str | None = None
    currency_normalized: str | None = None
    project_description: str | None = None
    customer_summary_redacted: str | None = None
    quoted_total_raw: str | None = None
    quoted_total_normalized: Decimal | None = None
    tax_info_raw: str | None = None
    tax_rate_normalized: Decimal | None = None
    discounts_raw: str | None = None
    requested_advance_raw: str | None = None
    requested_advance_normalized: Decimal | None = None
    payment_terms: str | None = None
    commercial_terms: list[str] = Field(default_factory=list)
    source_locators: dict[str, Any] = Field(default_factory=dict)
    extraction_warnings: list[str] = Field(default_factory=list)
    financial_inconsistency_flagged: bool = False
    financial_inconsistency_details: str | None = None
    extracted_at: datetime | None = None
    updated_at: datetime | None = None


class HistoricalExtractedItemResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: UUID
    company_id: UUID
    document_id: UUID
    line_index: int
    item_category: HistoricalItemCategory
    description: str
    brand: str | None = None
    model_number: str | None = None
    technical_specs: str | None = None
    normalized_spec_tokens: list[str] = Field(default_factory=list)
    quantity_raw: str | None = None
    quantity_normalized: Decimal | None = None
    unit_raw: str | None = None
    unit_normalized: str | None = None
    unit_rate_raw: str | None = None
    unit_rate_normalized: Decimal | None = None
    line_amount_raw: str | None = None
    line_amount_normalized: Decimal | None = None
    currency_code: str = "INR"
    tax_rate_raw: str | None = None
    page_number: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    source_locator: str | None = None
    confidence: Decimal | None = None
    provenance: HistoricalProvenance
    needs_review: bool = False
    missing_value_flags: list[str] = Field(default_factory=list)
    is_edited: bool = False


class HistoricalDocumentDetailResponse(BaseModel):
    document: HistoricalDocumentSummaryResponse
    latest_job: HistoricalProcessingJobResponse | None = None
    extraction: HistoricalExtractionMetadataResponse | None = None
    items: list[HistoricalExtractedItemResponse] = Field(default_factory=list)
    chunk_count: int = 0


class HistoricalRetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: Literal["full_pipeline", "extraction_only", "indexing_only"] = "full_pipeline"
    external_ai_authorized: bool | None = None


class HistoricalReviewMetadataPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quotation_reference_raw: str | None = Field(default=None, max_length=160)
    quotation_date_normalized: date | None = None
    currency_normalized: str | None = Field(default=None, max_length=12)
    project_description: str | None = Field(default=None, max_length=2000)
    quoted_total_normalized: Decimal | None = Field(default=None, ge=Decimal("0"))
    tax_rate_normalized: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    payment_terms: str | None = Field(default=None, max_length=2000)
    extraction_warnings: list[str] | None = None

    @field_validator("quotation_date_normalized", mode="before")
    @classmethod
    def _normalize_blank_date(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class HistoricalReviewItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    item_category: HistoricalItemCategory = "material"
    description: str = Field(min_length=1, max_length=2000)
    brand: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    technical_specs: str | None = Field(default=None, max_length=1000)
    quantity_normalized: Decimal | None = Field(default=None, ge=Decimal("0"))
    unit_normalized: str | None = Field(default=None, max_length=64)
    unit_rate_normalized: Decimal | None = Field(default=None, ge=Decimal("0"))
    line_amount_normalized: Decimal | None = Field(default=None, ge=Decimal("0"))
    currency_code: str = Field(default="INR", min_length=3, max_length=10)
    source_locator: str | None = Field(default=None, max_length=180)
    provenance: HistoricalProvenance = "human_corrected"
    needs_review: bool = False
    is_edited: bool = True
    missing_value_flags: list[str] = Field(default_factory=list)


class HistoricalSaveReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    metadata: HistoricalReviewMetadataPatch
    items: list[HistoricalReviewItemInput]
    review_notes: str | None = Field(default=None, max_length=2000)


class HistoricalReviewDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    expected_version: int = Field(ge=1)
    review_notes: str | None = Field(default=None, max_length=2000)


class HistoricalSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=400)
    use_semantic: bool = True
    date_from: date | None = None
    date_to: date | None = None
    chunk_types: list[str] | None = None
    review_statuses: list[HistoricalReviewStatus] | None = None
    limit: int = Field(default=15, ge=1, le=50)


class HistoricalSearchResultItem(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    document_date: date | None = None
    currency_code: str
    source_reference: str | None = None
    item_id: UUID | None = None
    chunk_type: str
    source_locator: str
    page_number: int | None = None
    section_title: str | None = None
    normalized_content: str
    exact_codes: list[str] = Field(default_factory=list)
    review_status: HistoricalReviewStatus
    is_trusted_approved: bool
    unreviewed_warning: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    matched_signals: list[str] = Field(default_factory=list)
    vector_similarity: float | None = None
    rrf_score: float


class HistoricalSearchResponse(BaseModel):
    query: str
    exact_terms: list[str]
    semantic_search_used: bool
    semantic_notice: str | None = None
    embedding_config_version: str
    total: int
    results: list[HistoricalSearchResultItem]
