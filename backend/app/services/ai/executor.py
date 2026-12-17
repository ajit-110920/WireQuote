"""Reliable centralized AI execution, retry policy, token reservation, and usage logging."""

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal
import math
import random
import time
from typing import TypeVar
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.core.config import Settings, _is_deprecated_ai_model
from app.core.tenant import TenantContext
from app.services.ai.base import AIProvider
from app.services.ai.models import (
    AIEmbeddingRequest,
    AIEmbeddingResponse,
    AIError,
    AIOperationType,
    AIStructuredResponse,
    AITextRequest,
    AITextResponse,
    AITokenUsage,
    AIUsageStatus,
    estimate_conservative_tokens,
)
from app.services.quotation_attestation import (
    build_ai_usage_begin_canonical_message,
    build_ai_usage_complete_canonical_message,
    sign_hmac_sha256_hex,
    validate_ai_signing_secret,
)
from app.services.supabase_rest import SupabaseRestClient

TResult = TypeVar("TResult")
TSchema = TypeVar("TSchema", bound=BaseModel)


def compute_backoff_seconds(
    *,
    attempt_index: int,
    retry_after_seconds: float | None = None,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
) -> float:
    """Compute bounded exponential backoff with jitter, honoring Retry-After hints."""
    exp_cap = min(max_delay, base_delay * (2**attempt_index))
    jittered = random.uniform(exp_cap * 0.5, exp_cap)
    if retry_after_seconds is not None and retry_after_seconds >= 0:
        return min(max_delay, max(jittered, retry_after_seconds))
    return jittered


def _map_error_to_usage_status(error: AIError) -> AIUsageStatus:
    if error.category == "safety_blocked":
        return "blocked"
    if error.category == "timeout":
        return "timed_out"
    if error.category == "rate_limit":
        return "rate_limited"
    if error.category == "cancelled":
        return "cancelled"
    return "failed"


def _add_opt_ints(a: int | None, b: int | None) -> int | None:
    if a is None and b is None:
        return None
    return (a or 0) + (b or 0)


def _accumulate_usage(acc: AITokenUsage, delta: AITokenUsage) -> tuple[AITokenUsage, bool]:
    """Sum known token telemetry across attempts; report whether delta carried any usage."""
    has_delta = any(
        val is not None
        for val in (
            delta.input_tokens,
            delta.output_tokens,
            delta.total_tokens,
            delta.estimated_cost_usd,
        )
    )
    if not has_delta:
        return acc, False

    in_tok = _add_opt_ints(acc.input_tokens, delta.input_tokens)
    out_tok = _add_opt_ints(acc.output_tokens, delta.output_tokens)
    tot_tok = _add_opt_ints(acc.total_tokens, delta.total_tokens)

    cost: Decimal | None
    if acc.estimated_cost_usd is not None and delta.estimated_cost_usd is not None:
        cost = acc.estimated_cost_usd + delta.estimated_cost_usd
    elif (
        acc.input_tokens is None
        and acc.output_tokens is None
        and acc.total_tokens is None
        and delta.estimated_cost_usd is not None
    ):
        cost = delta.estimated_cost_usd
    else:
        cost = None

    return (
        AITokenUsage(
            input_tokens=in_tok,
            output_tokens=out_tok,
            total_tokens=tot_tok,
            estimated_cost_usd=cost,
        ),
        True,
    )


class ReliableAIExecutor:
    """Orchestrates tenant-authorized, HMAC-attested, deadline-bounded AI executions."""

    def __init__(
        self,
        *,
        settings: Settings,
        provider: AIProvider,
        supabase: SupabaseRestClient,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._provider = provider
        self._supabase = supabase
        self._sleep = sleep_fn

    def _validate_ready_and_bounds(
        self,
        *,
        estimated_tokens: int,
        requested_model: str | None,
    ) -> None:
        if not self._settings.ai_enabled:
            raise AIError(
                category="disabled",
                message="Platform AI is currently disabled by server configuration.",
                retryable=False,
                http_status=503,
            )
        if not self._settings.is_ai_provider_configured:
            raise AIError(
                category="not_configured",
                message="AI provider credentials are not configured on the server.",
                retryable=False,
                http_status=503,
            )
        if requested_model and _is_deprecated_ai_model(requested_model):
            raise AIError(
                category="invalid_model",
                message=f"Model '{requested_model}' is deprecated and cannot be invoked.",
                retryable=False,
                http_status=400,
            )
        if estimated_tokens > self._settings.ai_max_input_tokens:
            raise AIError(
                category="invalid_request",
                message=(
                    f"Input size (~{estimated_tokens} estimated tokens) exceeds configured limit "
                    f"({self._settings.ai_max_input_tokens})."
                ),
                retryable=False,
                http_status=400,
            )

    def _build_begin_attestation(
        self,
        *,
        tenant: TenantContext,
        request_id: UUID,
        operation_type: AIOperationType,
        model: str,
        reserved_tokens: int,
        lease_seconds: int,
        expires_at_epoch: int,
    ) -> tuple[str, str]:
        secret = validate_ai_signing_secret(self._settings.ai_usage_attestation_secret)
        key_id = self._settings.ai_usage_attestation_key_id.strip() or "ai-v1"
        msg = build_ai_usage_begin_canonical_message(
            key_id=key_id,
            company_id=tenant.company_id,
            user_id=tenant.user.user_id,
            request_id=request_id,
            operation_type=operation_type,
            provider=self._provider.provider_name,
            model=model,
            reserved_tokens=reserved_tokens,
            lease_seconds=lease_seconds,
            expires_at_epoch=expires_at_epoch,
        )
        return key_id, sign_hmac_sha256_hex(secret, msg)

    def _build_complete_attestation(
        self,
        *,
        tenant: TenantContext,
        request_id: UUID,
        status_value: AIUsageStatus,
        model: str,
        usage: AITokenUsage,
        attempt_count: int,
        usage_is_partial: bool,
        duration_ms: int,
        error_category: str | None,
        expires_at_epoch: int,
    ) -> tuple[str, str]:
        secret = validate_ai_signing_secret(self._settings.ai_usage_attestation_secret)
        key_id = self._settings.ai_usage_attestation_key_id.strip() or "ai-v1"
        msg = build_ai_usage_complete_canonical_message(
            key_id=key_id,
            company_id=tenant.company_id,
            user_id=tenant.user.user_id,
            request_id=request_id,
            status_value=status_value,
            provider=self._provider.provider_name,
            model=model,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            total_tokens=usage.total_tokens,
            estimated_cost_usd=usage.estimated_cost_usd,
            attempt_count=attempt_count,
            usage_is_partial=usage_is_partial,
            duration_ms=duration_ms,
            error_category=error_category,
            expires_at_epoch=expires_at_epoch,
        )
        return key_id, sign_hmac_sha256_hex(secret, msg)

    async def _execute_with_accounting(
        self,
        *,
        tenant: TenantContext,
        operation_type: AIOperationType,
        model: str,
        estimated_input_tokens: int,
        reserved_tokens: int,
        requested_model: str | None,
        per_attempt_timeout_seconds: float | None,
        call_fn: Callable[[float], Awaitable[TResult]],
        extract_usage_fn: Callable[[TResult], AITokenUsage],
    ) -> TResult:
        self._validate_ready_and_bounds(
            estimated_tokens=estimated_input_tokens,
            requested_model=requested_model,
        )

        effective_total_timeout = float(self._settings.ai_total_timeout_seconds)
        effective_req_timeout = float(
            per_attempt_timeout_seconds or self._settings.ai_request_timeout_seconds
        )
        # Keep DB lease >= 30s longer than the hard Python overall deadline so active requests never lose slots.
        lease_seconds = min(600, max(60, math.ceil(effective_total_timeout) + 30))

        request_id = uuid4()
        ttl = max(60, int(self._settings.ai_usage_attestation_ttl_seconds))
        begin_exp = int(time.time()) + ttl
        key_id, begin_hmac = self._build_begin_attestation(
            tenant=tenant,
            request_id=request_id,
            operation_type=operation_type,
            model=model,
            reserved_tokens=reserved_tokens,
            lease_seconds=lease_seconds,
            expires_at_epoch=begin_exp,
        )

        await self._supabase.record_ai_usage_begin(
            company_id=tenant.company_id,
            request_id=request_id,
            operation_type=operation_type,
            provider=self._provider.provider_name,
            model=model,
            reserved_tokens=reserved_tokens,
            lease_seconds=lease_seconds,
            expires_at_epoch=begin_exp,
            key_id=key_id,
            attestation_hmac=begin_hmac,
            access_token=tenant.user.access_token,
        )

        started = time.perf_counter()
        deadline = started + effective_total_timeout
        final_status: AIUsageStatus = "failed"
        accumulated_usage = AITokenUsage()
        attempt_count = 0
        saw_unknown_attempt = False
        final_error_category: str | None = "unexpected_provider_error"

        try:
            max_retries = max(0, int(self._settings.ai_max_retries))
            last_error: AIError | None = None

            for attempt in range(max_retries + 1):
                remaining = deadline - time.perf_counter()
                if remaining <= 0.05:
                    saw_unknown_attempt = saw_unknown_attempt or (attempt_count == 0)
                    last_error = last_error or AIError(
                        category="timeout",
                        message="Overall AI request execution deadline exceeded.",
                        retryable=False,
                        http_status=504,
                    )
                    final_status = "timed_out"
                    final_error_category = "timeout"
                    raise last_error

                attempt_count += 1
                bounded_timeout = min(effective_req_timeout, remaining)

                try:
                    result = await asyncio.wait_for(
                        call_fn(bounded_timeout),
                        timeout=remaining,
                    )
                    delta_usage = extract_usage_fn(result)
                    accumulated_usage, has_delta = _accumulate_usage(accumulated_usage, delta_usage)
                    if not has_delta:
                        saw_unknown_attempt = True
                    final_status = "succeeded"
                    final_error_category = None
                    return result
                except asyncio.CancelledError:
                    saw_unknown_attempt = True
                    final_status = "cancelled"
                    final_error_category = "cancelled"
                    raise
                except (asyncio.TimeoutError, TimeoutError) as exc:
                    saw_unknown_attempt = True
                    last_error = AIError(
                        category="timeout",
                        message="AI request exceeded execution timeout.",
                        retryable=True,
                        http_status=504,
                    )
                    if attempt >= max_retries:
                        final_status = "timed_out"
                        final_error_category = "timeout"
                        raise last_error from exc
                except AIError as exc:
                    last_error = exc
                    if exc.usage is not None:
                        accumulated_usage, has_delta = _accumulate_usage(accumulated_usage, exc.usage)
                        if not has_delta:
                            saw_unknown_attempt = True
                    else:
                        saw_unknown_attempt = True

                    if not exc.retryable or attempt >= max_retries:
                        final_status = _map_error_to_usage_status(exc)
                        final_error_category = exc.category
                        raise

                # Check remaining budget before sleeping for retry backoff
                remaining_after_err = deadline - time.perf_counter()
                delay = compute_backoff_seconds(
                    attempt_index=attempt,
                    retry_after_seconds=last_error.retry_after_seconds if last_error else None,
                )
                if remaining_after_err - delay < 0.25:
                    final_status = _map_error_to_usage_status(last_error) if last_error else "timed_out"
                    final_error_category = last_error.category if last_error else "timeout"
                    assert last_error is not None
                    raise last_error

                await self._sleep(delay)

            assert last_error is not None
            raise last_error
        finally:
            duration_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
            usage_is_partial = saw_unknown_attempt
            # Never report exact provider cost if any attempt failed/timed out with unknown usage
            settled_usage = (
                accumulated_usage.model_copy(update={"estimated_cost_usd": None})
                if usage_is_partial and accumulated_usage.estimated_cost_usd is not None
                else accumulated_usage
            )
            complete_exp = int(time.time()) + ttl
            comp_key_id, comp_hmac = self._build_complete_attestation(
                tenant=tenant,
                request_id=request_id,
                status_value=final_status,
                model=model,
                usage=settled_usage,
                attempt_count=max(1, attempt_count),
                usage_is_partial=usage_is_partial,
                duration_ms=duration_ms,
                error_category=final_error_category,
                expires_at_epoch=complete_exp,
            )
            try:
                await asyncio.shield(
                    self._supabase.record_ai_usage_complete(
                        company_id=tenant.company_id,
                        request_id=request_id,
                        status_value=final_status,
                        provider=self._provider.provider_name,
                        model=model,
                        input_tokens=settled_usage.input_tokens,
                        output_tokens=settled_usage.output_tokens,
                        total_tokens=settled_usage.total_tokens,
                        estimated_cost_usd=settled_usage.estimated_cost_usd,
                        attempt_count=max(1, attempt_count),
                        usage_is_partial=usage_is_partial,
                        duration_ms=duration_ms,
                        error_category=final_error_category,
                        expires_at_epoch=complete_exp,
                        key_id=comp_key_id,
                        attestation_hmac=comp_hmac,
                        access_token=tenant.user.access_token,
                    )
                )
            except Exception:
                # Never mask the primary execution outcome if completion logging encounters shutdown/network issues
                pass

    async def generate_text(
        self,
        *,
        tenant: TenantContext,
        request: AITextRequest,
        operation_type: AIOperationType = "text_generation",
    ) -> AITextResponse:
        model = (request.model or self._settings.ai_generation_model).strip()
        estimated = estimate_conservative_tokens(
            f"{request.system_instruction or ''}\n{request.prompt}"
        )
        max_out = int(request.max_output_tokens or self._settings.ai_max_output_tokens)
        reserved_tokens = estimated + max_out
        return await self._execute_with_accounting(
            tenant=tenant,
            operation_type=operation_type,
            model=model,
            estimated_input_tokens=estimated,
            reserved_tokens=reserved_tokens,
            requested_model=request.model,
            per_attempt_timeout_seconds=request.timeout_seconds,
            call_fn=lambda t: self._provider.generate_text(
                request.model_copy(update={"timeout_seconds": max(1.0, t)})
                if t >= 1.0
                else request
            ),
            extract_usage_fn=lambda resp: resp.usage,
        )

    async def generate_structured(
        self,
        *,
        tenant: TenantContext,
        request: AITextRequest,
        schema_model: type[TSchema],
        operation_type: AIOperationType = "structured_generation",
    ) -> AIStructuredResponse[TSchema]:
        model = (request.model or self._settings.ai_generation_model).strip()
        estimated = estimate_conservative_tokens(
            f"{request.system_instruction or ''}\n{request.prompt}"
        )
        max_out = int(request.max_output_tokens or self._settings.ai_max_output_tokens)
        reserved_tokens = estimated + max_out
        return await self._execute_with_accounting(
            tenant=tenant,
            operation_type=operation_type,
            model=model,
            estimated_input_tokens=estimated,
            reserved_tokens=reserved_tokens,
            requested_model=request.model,
            per_attempt_timeout_seconds=request.timeout_seconds,
            call_fn=lambda t: self._provider.generate_structured(
                request.model_copy(update={"timeout_seconds": max(1.0, t)})
                if t >= 1.0
                else request,
                schema_model,
            ),
            extract_usage_fn=lambda resp: resp.usage,
        )

    async def generate_embeddings(
        self,
        *,
        tenant: TenantContext,
        request: AIEmbeddingRequest,
    ) -> AIEmbeddingResponse:
        model = (request.model or self._settings.ai_embedding_model).strip()
        estimated = sum(estimate_conservative_tokens(item) for item in request.contents)
        return await self._execute_with_accounting(
            tenant=tenant,
            operation_type="embedding",
            model=model,
            estimated_input_tokens=estimated,
            reserved_tokens=estimated,
            requested_model=request.model,
            per_attempt_timeout_seconds=request.timeout_seconds,
            call_fn=lambda t: self._provider.generate_embeddings(
                request.model_copy(update={"timeout_seconds": max(1.0, t)})
                if t >= 1.0
                else request
            ),
            extract_usage_fn=lambda resp: resp.usage,
        )
