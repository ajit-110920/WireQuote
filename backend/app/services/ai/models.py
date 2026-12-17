"""Provider-independent AI contracts, error classifications, and secret redaction."""

from collections.abc import Sequence
from decimal import Decimal
import re
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

AIProviderName = Literal["gemini"]
AIOperationType = Literal[
    "text_generation",
    "structured_generation",
    "embedding",
    "smoke_test",
]
AIUsageStatus = Literal[
    "in_progress",
    "succeeded",
    "failed",
    "blocked",
    "timed_out",
    "rate_limited",
    "cancelled",
]
AIErrorCategory = Literal[
    "disabled",
    "not_configured",
    "authentication",
    "invalid_model",
    "invalid_request",
    "rate_limit",
    "quota_exhausted",
    "network",
    "timeout",
    "temporary_provider_error",
    "invalid_structured_response",
    "safety_blocked",
    "response_too_large",
    "cancelled",
    "usage_limit_exceeded",
    "unexpected_provider_error",
]

TSchema = TypeVar("TSchema", bound=BaseModel)

_API_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z\-_]{16,}"),
    re.compile(r"(?i)(x-goog-api-key|api_key|apikey|authorization|bearer)\s*[:=]\s*['\"]?([^\s,;'\"]+)"),
    re.compile(r"(?i)([?&](?:key|api_key|token)=)([^&\s]+)"),
    re.compile(r"sk-[0-9A-Za-z\-_]{16,}"),
)


def redact_sensitive_text(
    text: str | None,
    extra_secrets: Sequence[str | None] = (),
) -> str:
    """Scrub API keys, bearer tokens, and explicit secrets from error strings and logs."""
    if not text:
        return ""
    sanitized = str(text).replace("\r", " ").replace("\n", " ").strip()
    for secret in extra_secrets:
        if secret and len(secret.strip()) >= 6:
            sanitized = sanitized.replace(secret.strip(), "[REDACTED]")
    sanitized = _API_KEY_PATTERNS[0].sub("[REDACTED_API_KEY]", sanitized)
    sanitized = _API_KEY_PATTERNS[1].sub(r"\1=[REDACTED]", sanitized)
    sanitized = _API_KEY_PATTERNS[2].sub(r"\1[REDACTED]", sanitized)
    sanitized = _API_KEY_PATTERNS[3].sub("[REDACTED_API_KEY]", sanitized)
    if len(sanitized) > 300:
        sanitized = sanitized[:297] + "..."
    return sanitized


def estimate_conservative_tokens(text: str) -> int:
    """Conservative upper-bound token estimate (~3 chars/token) for pre-flight guards."""
    cleaned = text.strip()
    if not cleaned:
        return 0
    return max(1, (len(cleaned) + 2) // 3)


class AITokenUsage(BaseModel):
    """Reported provider token counts without fabricating unavailable metrics."""

    model_config = ConfigDict(extra="forbid")

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    estimated_cost_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


class AIError(Exception):
    """Provider-independent classified exception raised by AI execution layers."""

    def __init__(
        self,
        *,
        category: AIErrorCategory,
        message: str,
        retryable: bool,
        http_status: int,
        retry_after_seconds: float | None = None,
        usage: AITokenUsage | None = None,
    ) -> None:
        clean_msg = redact_sensitive_text(message)
        super().__init__(clean_msg)
        self.category: AIErrorCategory = category
        self.message: str = clean_msg
        self.retryable: bool = retryable
        self.http_status: int = http_status
        self.retry_after_seconds: float | None = retry_after_seconds
        self.usage: AITokenUsage | None = usage


class AITextRequest(BaseModel):
    """Validated input contract for text or structured AI generation."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=250_000)
    system_instruction: str | None = Field(default=None, max_length=32_000)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    temperature: float | None = Field(default=0.2, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, ge=64, le=65536)
    max_response_bytes: int | None = Field(default=None, ge=1024, le=1_048_576)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=120.0)
    thinking_level: Literal["low", "medium", "high"] | None = None


class AITextResponse(BaseModel):
    """Provider-independent text generation result."""

    model_config = ConfigDict(extra="forbid")

    text: str
    provider: AIProviderName
    model: str
    usage: AITokenUsage
    duration_ms: int = Field(ge=0)
    finish_reason: str | None = None


class AIStructuredResponse(BaseModel, Generic[TSchema]):
    """Provider-independent validated structured JSON output."""

    model_config = ConfigDict(extra="forbid")

    parsed: TSchema
    raw_text: str
    provider: AIProviderName
    model: str
    usage: AITokenUsage
    duration_ms: int = Field(ge=0)
    finish_reason: str | None = None


class AIEmbeddingRequest(BaseModel):
    """Validated input contract for embedding generation."""

    model_config = ConfigDict(extra="forbid")

    contents: list[str] = Field(min_length=1, max_length=100)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    output_dimensionality: int | None = Field(default=None, ge=128, le=3072)
    task_type: str | None = Field(default=None, max_length=64)
    timeout_seconds: float | None = Field(default=None, ge=1.0, le=120.0)


class AIEmbeddingResponse(BaseModel):
    """Provider-independent embedding vector output."""

    model_config = ConfigDict(extra="forbid")

    embeddings: list[list[float]]
    dimensions: int | None = Field(default=None, ge=1)
    provider: AIProviderName
    model: str
    usage: AITokenUsage
    duration_ms: int = Field(ge=0)


class AISmokeTestSchema(BaseModel):
    """Fixed schema used solely for controlled synthetic provider smoke testing."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    domain: Literal["electrical_contracting"]
    echo_code: str = Field(min_length=2, max_length=40)
    schema_version: int = Field(ge=1, le=10)


class AIModelCapability(BaseModel):
    """Metadata-only model capability check returned by provider models.get()."""

    model_config = ConfigDict(extra="forbid")

    requested_role: Literal["generation", "embedding"]
    model: str
    found: bool
    supported_actions: list[str] = Field(default_factory=list)
    supports_requested_action: bool = False
    input_token_limit: int | None = None
    output_token_limit: int | None = None
    error_message: str | None = None
