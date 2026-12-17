"""Pydantic request and response schemas for WireQuote AI infrastructure APIs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.services.ai.models import (
    AIErrorCategory,
    AIModelCapability,
    AIOperationType,
    AIProviderName,
    AISmokeTestSchema,
    AIUsageStatus,
)


class CompanyAISettingsResponse(BaseModel):
    """Per-company AI enablement and usage limit configuration."""

    model_config = ConfigDict(extra="forbid")

    company_id: UUID
    is_ai_enabled: bool
    monthly_request_limit: int = Field(ge=0, le=1_000_000)
    monthly_token_limit: int | None = Field(default=None, ge=0, le=1_000_000_000)
    max_concurrent_requests: int = Field(ge=1, le=50)
    updated_at: datetime | None = None


class CompanyAISettingsUpdateRequest(BaseModel):
    """Owner/admin partial update payload for company AI usage limits."""

    model_config = ConfigDict(extra="forbid")

    is_ai_enabled: bool | None = None
    monthly_request_limit: int | None = Field(default=None, ge=0, le=1_000_000)
    monthly_token_limit: int | None = Field(default=None, ge=0, le=1_000_000_000)
    clear_monthly_token_limit: bool = False
    max_concurrent_requests: int | None = Field(default=None, ge=1, le=50)


class AIStatusResponse(BaseModel):
    """Non-secret platform and company AI availability metadata."""

    model_config = ConfigDict(extra="forbid")

    ai_enabled: bool
    provider_configured: bool
    available: bool
    company_available: bool
    unavailable_reason: str | None = None
    provider: AIProviderName
    generation_model: str
    embedding_model: str
    request_timeout_seconds: float
    total_timeout_seconds: float
    max_retries: int
    max_input_tokens: int
    max_output_tokens: int
    max_response_bytes: int
    settings: CompanyAISettingsResponse


class AIUsageSummaryResponse(BaseModel):
    """Aggregated current billing-period usage counters for the active company."""

    model_config = ConfigDict(extra="forbid")

    billing_period_start: date
    requests_used: int = Field(ge=0)
    succeeded_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    active_concurrent_requests: int = Field(ge=0)
    reserved_tokens: int = Field(default=0, ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    partial_usage_count: int = Field(default=0, ge=0)
    estimated_cost_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


class AIUsageLogEntryResponse(BaseModel):
    """Sanitized telemetry entry from public.ai_usage_logs (zero raw prompt/response data)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID
    company_id: UUID
    user_id: UUID
    request_id: UUID
    operation_type: AIOperationType
    provider: str
    model: str
    reserved_tokens: int = Field(default=0, ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: Decimal | None = None
    attempt_count: int = Field(default=1, ge=1)
    usage_is_partial: bool = False
    status: AIUsageStatus
    duration_ms: int | None = None
    error_category: AIErrorCategory | Literal["lease_expired"] | str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AIUsageResponse(BaseModel):
    """Combined company AI settings, monthly summary, and recent telemetry logs."""

    model_config = ConfigDict(extra="forbid")

    settings: CompanyAISettingsResponse
    summary: AIUsageSummaryResponse
    recent_logs: list[AIUsageLogEntryResponse]


class AISmokeTestResponse(BaseModel):
    """Result of a controlled synthetic provider connectivity and structured schema check."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    provider: AIProviderName
    model: str
    duration_ms: int = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: Decimal | None = None
    parsed: AISmokeTestSchema


class AIModelVerificationResponse(BaseModel):
    """Zero-generation-cost metadata verification response for configured AI models."""

    model_config = ConfigDict(extra="forbid")

    provider: AIProviderName
    models: list[AIModelCapability]
