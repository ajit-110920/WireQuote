"""Google Gemini AIProvider implementation backed by the official google-genai SDK."""

import asyncio
import json
import math
import time
from typing import Any, TypeVar
from weakref import WeakKeyDictionary

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
import httpx2
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.services.ai.base import AIProvider
from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIModelCapability,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
    redact_sensitive_text,
)
from app.services.ai.pricing import estimate_ai_cost_usd

TModel = TypeVar("TModel", bound=BaseModel)

_SAFETY_FINISH_REASONS: frozenset[str] = frozenset(
    {
        "SAFETY",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "MODEL_ARMOR",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
    }
)


def _extract_finish_reason(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    raw = getattr(candidates[0], "finish_reason", None)
    if raw is None:
        return None
    val = getattr(raw, "value", raw)
    return str(val).upper()


def _extract_block_reason(response: Any) -> str | None:
    feedback = getattr(response, "prompt_feedback", None)
    if not feedback:
        return None
    block_reason = getattr(feedback, "block_reason", None)
    if block_reason is None:
        return None
    return str(getattr(block_reason, "value", block_reason)).upper()


def _extract_usage(
    *,
    response: Any,
    model: str,
) -> AITokenUsage:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return AITokenUsage()
    input_tokens = getattr(meta, "prompt_token_count", None)
    output_tokens = getattr(meta, "candidates_token_count", None)
    total_tokens = getattr(meta, "total_token_count", None)
    cost = estimate_ai_cost_usd(
        provider="gemini",
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return AITokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=cost,
    )


def _parse_retry_after(exc: genai_errors.APIError) -> float | None:
    resp = getattr(exc, "response", None)
    headers = getattr(resp, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        parsed = float(str(raw).strip())
        if math.isfinite(parsed) and parsed >= 0:
            return min(parsed, 60.0)
    except ValueError:
        return None
    return None


def _classify_api_error(exc: genai_errors.APIError, api_key: str) -> AIError:
    code = int(getattr(exc, "code", 0) or 0)
    status_text = str(getattr(exc, "status", "") or "").upper()
    raw_msg = redact_sensitive_text(getattr(exc, "message", None) or str(exc), (api_key,))
    lower_msg = raw_msg.lower()
    retry_after = _parse_retry_after(exc)

    if code in {401, 403} or "api key not valid" in lower_msg or "permission_denied" in status_text.lower():
        return AIError(
            category="authentication",
            message="AI provider authentication failed.",
            retryable=False,
            http_status=502,
        )

    if code == 404 or ("model" in lower_msg and ("not found" in lower_msg or "not supported" in lower_msg)):
        return AIError(
            category="invalid_model",
            message=f"Configured AI model rejected by provider: {raw_msg}",
            retryable=False,
            http_status=502,
        )

    if code == 429 or "RESOURCE_EXHAUSTED" in status_text:
        is_hard_quota = any(
            token in lower_msg
            for token in (
                "exceeded your current quota",
                "billing",
                "insufficient quota",
                "plan and billing",
            )
        )
        if is_hard_quota:
            return AIError(
                category="quota_exhausted",
                message="AI provider quota has been exhausted.",
                retryable=False,
                http_status=503,
            )
        return AIError(
            category="rate_limit",
            message="AI provider rate limit reached. Please retry shortly.",
            retryable=True,
            http_status=429,
            retry_after_seconds=retry_after,
        )

    if code in {408, 504}:
        return AIError(
            category="timeout",
            message="AI provider request timed out.",
            retryable=True,
            http_status=504,
            retry_after_seconds=retry_after,
        )

    if code >= 500:
        return AIError(
            category="temporary_provider_error",
            message="AI provider is temporarily unavailable.",
            retryable=True,
            http_status=503,
            retry_after_seconds=retry_after,
        )

    if 400 <= code < 500:
        return AIError(
            category="invalid_request",
            message=f"AI provider rejected the request: {raw_msg}",
            retryable=False,
            http_status=400,
        )

    return AIError(
        category="unexpected_provider_error",
        message="Unexpected AI provider error.",
        retryable=False,
        http_status=502,
    )


class GeminiAIProvider(AIProvider):
    """Async Google GenAI provider reusing per-event-loop SDK clients safely."""

    provider_name = "gemini"
    _loop_clients: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple[str, int], genai.Client]] = (
        WeakKeyDictionary()
    )

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _require_api_key(self) -> str:
        api_key = self._settings.normalized_gemini_api_key
        if not api_key:
            raise AIError(
                category="not_configured",
                message="AI provider credentials are not configured on the server.",
                retryable=False,
                http_status=503,
            )
        return api_key

    def _get_client(self, *, api_key: str, timeout_seconds: float) -> genai.Client:
        timeout_ms = max(1000, int(round(timeout_seconds * 1000)))
        loop = asyncio.get_running_loop()
        loop_bucket = self._loop_clients.get(loop)
        if loop_bucket is None:
            loop_bucket = {}
            self._loop_clients[loop] = loop_bucket

        cache_key = (api_key, timeout_ms)
        client = loop_bucket.get(cache_key)
        if client is None:
            client = genai.Client(
                api_key=api_key,
                http_options=genai_types.HttpOptions(
                    timeout=timeout_ms,
                    # Disable SDK-level retries so ReliableAIExecutor controls backoff, jitter, and usage accounting cleanly.
                    retry_options=genai_types.HttpRetryOptions(attempts=1),
                ),
            )
            loop_bucket[cache_key] = client
        return client

    @classmethod
    async def aclose_all(cls) -> None:
        """Close all pooled GenAI async clients for the active shutting-down event loop."""
        current_loop = asyncio.get_running_loop()
        for loop, bucket in list(cls._loop_clients.items()):
            if loop.is_closed():
                cls._loop_clients.pop(loop, None)
            elif loop is current_loop:
                cls._loop_clients.pop(loop, None)
                for client in bucket.values():
                    try:
                        await client.aio.aclose()
                    except Exception:
                        pass
                    try:
                        client.close()
                    except Exception:
                        pass

    async def aclose(self) -> None:
        await self.aclose_all()

    async def _invoke_generate_content(
        self,
        *,
        request: AITextRequest,
        response_schema: dict[str, Any] | None,
    ) -> tuple[str, str, AITokenUsage, int, str | None]:
        api_key = self._require_api_key()
        model = (request.model or self._settings.ai_generation_model).strip()
        timeout_s = float(request.timeout_seconds or self._settings.ai_request_timeout_seconds)
        max_out = int(request.max_output_tokens or self._settings.ai_max_output_tokens)
        max_bytes = int(request.max_response_bytes or self._settings.ai_max_response_bytes)

        config_kwargs: dict[str, Any] = {
            "max_output_tokens": max_out,
            "temperature": request.temperature,
        }
        if request.system_instruction:
            config_kwargs["system_instruction"] = request.system_instruction
        if request.thinking_level is not None:
            config_kwargs["thinking_config"] = genai_types.ThinkingConfig(
                thinking_level=request.thinking_level.upper()
            )
        if response_schema is not None:
            config_kwargs["response_mime_type"] = "application/json"
            config_kwargs["response_json_schema"] = response_schema

        config = genai_types.GenerateContentConfig(**config_kwargs)
        client = self._get_client(api_key=api_key, timeout_seconds=timeout_s)

        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model,
                    contents=request.prompt,
                    config=config,
                ),
                timeout=timeout_s,
            )
        except asyncio.CancelledError:
            raise
        except AIError:
            raise
        except (asyncio.TimeoutError, TimeoutError, httpx2.TimeoutException) as exc:
            raise AIError(
                category="timeout",
                message="AI generation request timed out.",
                retryable=True,
                http_status=504,
            ) from exc
        except genai_errors.APIError as exc:
            raise _classify_api_error(exc, api_key) from exc
        except (httpx2.RequestError, ConnectionError, OSError) as exc:
            raise AIError(
                category="network",
                message="Network error while communicating with AI provider.",
                retryable=True,
                http_status=503,
            ) from exc
        except Exception as exc:
            raise AIError(
                category="unexpected_provider_error",
                message=f"Unexpected AI provider failure: {redact_sensitive_text(str(exc), (api_key,))}",
                retryable=False,
                http_status=502,
            ) from exc

        duration_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
        usage = _extract_usage(response=response, model=model)
        block_reason = _extract_block_reason(response)
        finish_reason = _extract_finish_reason(response)

        if block_reason or (finish_reason and finish_reason in _SAFETY_FINISH_REASONS):
            raise AIError(
                category="safety_blocked",
                message=f"AI output blocked by safety filter ({block_reason or finish_reason}).",
                retryable=False,
                http_status=422,
                usage=usage,
            )

        raw_text = getattr(response, "text", None) or ""
        if len(raw_text.encode("utf-8")) > max_bytes:
            raise AIError(
                category="response_too_large",
                message=f"AI response exceeded configured byte limit ({max_bytes} bytes).",
                retryable=False,
                http_status=502,
                usage=usage,
            )

        if not raw_text.strip():
            raise AIError(
                category="invalid_structured_response" if response_schema else "unexpected_provider_error",
                message="AI provider returned an empty response.",
                retryable=False,
                http_status=502,
                usage=usage,
            )

        return raw_text, model, usage, duration_ms, finish_reason

    async def generate_text(self, request: AITextRequest) -> AITextResponse:
        raw_text, model, usage, duration_ms, finish_reason = await self._invoke_generate_content(
            request=request,
            response_schema=None,
        )
        return AITextResponse(
            text=raw_text,
            provider="gemini",
            model=model,
            usage=usage,
            duration_ms=duration_ms,
            finish_reason=finish_reason,
        )

    async def generate_structured(
        self,
        request: AITextRequest,
        schema_model: type[TModel],
    ) -> AIStructuredResponse[TModel]:
        raw_text, model, usage, duration_ms, finish_reason = await self._invoke_generate_content(
            request=request,
            response_schema=schema_model.model_json_schema(),
        )
        try:
            parsed = schema_model.model_validate_json(raw_text)
        except (ValidationError, json.JSONDecodeError, ValueError) as exc:
            raise AIError(
                category="invalid_structured_response",
                message=f"AI returned invalid structured output: {redact_sensitive_text(str(exc))}",
                retryable=False,
                http_status=502,
                usage=usage,
            ) from exc

        return AIStructuredResponse[TModel](
            parsed=parsed,
            raw_text=raw_text,
            provider="gemini",
            model=model,
            usage=usage,
            duration_ms=duration_ms,
            finish_reason=finish_reason,
        )

    async def generate_embeddings(
        self,
        request: AIEmbeddingRequest,
    ) -> AIEmbeddingResponse:
        api_key = self._require_api_key()
        model = (request.model or self._settings.ai_embedding_model).strip()
        timeout_s = float(request.timeout_seconds or self._settings.ai_request_timeout_seconds)

        config_kwargs: dict[str, Any] = {}
        if request.output_dimensionality is not None:
            config_kwargs["output_dimensionality"] = request.output_dimensionality
        if request.task_type:
            config_kwargs["task_type"] = request.task_type
        config = genai_types.EmbedContentConfig(**config_kwargs) if config_kwargs else None

        client = self._get_client(api_key=api_key, timeout_seconds=timeout_s)
        started = time.perf_counter()
        try:
            response = await asyncio.wait_for(
                client.aio.models.embed_content(
                    model=model,
                    contents=request.contents,
                    config=config,
                ),
                timeout=timeout_s,
            )
        except asyncio.CancelledError:
            raise
        except AIError:
            raise
        except (asyncio.TimeoutError, TimeoutError, httpx2.TimeoutException) as exc:
            raise AIError(
                category="timeout",
                message="AI embedding request timed out.",
                retryable=True,
                http_status=504,
            ) from exc
        except genai_errors.APIError as exc:
            raise _classify_api_error(exc, api_key) from exc
        except (httpx2.RequestError, ConnectionError, OSError) as exc:
            raise AIError(
                category="network",
                message="Network error while communicating with AI embedding service.",
                retryable=True,
                http_status=503,
            ) from exc
        except Exception as exc:
            raise AIError(
                category="unexpected_provider_error",
                message=f"Unexpected AI embedding failure: {redact_sensitive_text(str(exc), (api_key,))}",
                retryable=False,
                http_status=502,
            ) from exc

        duration_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
        vectors: list[list[float]] = []
        for item in getattr(response, "embeddings", None) or []:
            vals = getattr(item, "values", None)
            if isinstance(vals, list):
                vectors.append([float(v) for v in vals])

        if len(vectors) != len(request.contents):
            raise AIError(
                category="unexpected_provider_error",
                message="AI embedding response vector count did not match input count.",
                retryable=False,
                http_status=502,
            )

        usage = _extract_usage(response=response, model=model)
        dimensions = len(vectors[0]) if vectors else None
        return AIEmbeddingResponse(
            embeddings=vectors,
            dimensions=dimensions,
            provider="gemini",
            model=model,
            usage=usage,
            duration_ms=duration_ms,
        )

    async def verify_models(
        self,
        *,
        generation_model: str,
        embedding_model: str,
    ) -> list[AIModelCapability]:
        """Inspect model metadata via models.get without consuming generation tokens."""
        api_key = self._require_api_key()
        timeout_s = float(self._settings.ai_request_timeout_seconds)
        client = self._get_client(api_key=api_key, timeout_seconds=timeout_s)

        checks: tuple[tuple[str, str, str], ...] = (
            ("generation", generation_model.strip(), "generateContent"),
            ("embedding", embedding_model.strip(), "embedContent"),
        )
        results: list[AIModelCapability] = []

        for role, model_name, required_action in checks:
            try:
                info = await asyncio.wait_for(
                    client.aio.models.get(model=model_name),
                    timeout=timeout_s,
                )
                raw_actions = getattr(info, "supported_actions", None) or []
                actions = [str(a) for a in raw_actions]
                # Some SDK versions return supported_actions explicitly; if populated, require action match.
                supports_action = (
                    any(a.lower() == required_action.lower() for a in actions)
                    if actions
                    else True
                )
                results.append(
                    AIModelCapability(
                        requested_role=role,  # type: ignore[arg-type]
                        model=model_name,
                        found=True,
                        supported_actions=actions,
                        supports_requested_action=supports_action,
                        input_token_limit=getattr(info, "input_token_limit", None),
                        output_token_limit=getattr(info, "output_token_limit", None),
                    )
                )
            except genai_errors.APIError as exc:
                classified = _classify_api_error(exc, api_key)
                results.append(
                    AIModelCapability(
                        requested_role=role,  # type: ignore[arg-type]
                        model=model_name,
                        found=False,
                        supports_requested_action=False,
                        error_message=classified.message,
                    )
                )
            except Exception as exc:
                results.append(
                    AIModelCapability(
                        requested_role=role,  # type: ignore[arg-type]
                        model=model_name,
                        found=False,
                        supports_requested_action=False,
                        error_message=redact_sensitive_text(str(exc), (api_key,)),
                    )
                )

        return results
