"""Modular AI infrastructure package decoupled from vendor SDKs."""

from app.services.ai.base import AIProvider
from app.services.ai.executor import ReliableAIExecutor, compute_backoff_seconds
from app.services.ai.gemini_provider import GeminiAIProvider
from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIErrorCategory,
    AIModelCapability,
    AIOperationType,
    AIProviderName,
    AISmokeTestSchema,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
    AIUsageStatus,
    redact_sensitive_text,
)

__all__ = [
    "AIEmbeddingRequest",
    "AIEmbeddingResponse",
    "AIError",
    "AIErrorCategory",
    "AIModelCapability",
    "AIOperationType",
    "AIProvider",
    "AIProviderName",
    "AISmokeTestSchema",
    "AIStructuredResponse",
    "AITextRequest",
    "AITextResponse",
    "AITokenUsage",
    "AIUsageStatus",
    "GeminiAIProvider",
    "ReliableAIExecutor",
    "compute_backoff_seconds",
    "redact_sensitive_text",
]
