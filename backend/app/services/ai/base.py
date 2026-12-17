"""Abstract provider interface decoupling business logic from AI vendor SDKs."""

from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel

from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIModelCapability,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
)

TModel = TypeVar("TModel", bound=BaseModel)


class AIProvider(ABC):
    """Vendor-neutral asynchronous contract for AI model providers."""

    provider_name: str

    @abstractmethod
    async def generate_text(self, request: AITextRequest) -> AITextResponse:
        """Generate plain text output."""

    @abstractmethod
    async def generate_structured(
        self,
        request: AITextRequest,
        schema_model: type[TModel],
    ) -> AIStructuredResponse[TModel]:
        """Generate and validate structured output conforming to schema_model."""

    @abstractmethod
    async def generate_embeddings(
        self,
        request: AIEmbeddingRequest,
    ) -> AIEmbeddingResponse:
        """Generate embedding vectors for input strings."""

    @abstractmethod
    async def verify_models(
        self,
        *,
        generation_model: str,
        embedding_model: str,
    ) -> list[AIModelCapability]:
        """Verify model availability and supported capabilities without paid inference calls."""

    @abstractmethod
    async def aclose(self) -> None:
        """Release underlying HTTP/SDK client resources."""
