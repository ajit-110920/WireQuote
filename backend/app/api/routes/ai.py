"""Authenticated, tenant-scoped AI status, settings, usage, and synthetic smoke-test routes."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.config import Settings, get_settings
from app.core.tenant import TenantContext, get_tenant_context, require_company_admin
from app.schemas.ai import (
    AIModelVerificationResponse,
    AISmokeTestResponse,
    AIStatusResponse,
    AIUsageLogEntryResponse,
    AIUsageResponse,
    AIUsageSummaryResponse,
    CompanyAISettingsResponse,
    CompanyAISettingsUpdateRequest,
)
from app.services.ai import (
    AIError,
    AIProvider,
    AISmokeTestSchema,
    AITextRequest,
    GeminiAIProvider,
    ReliableAIExecutor,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/ai", tags=["ai"])


def get_ai_provider(settings: Settings = Depends(get_settings)) -> AIProvider:
    """Dependency providing the configured AI provider without coupling routes to vendor SDKs."""
    return GeminiAIProvider(settings=settings)


@router.get(
    "/status",
    response_model=AIStatusResponse,
    summary="Get AI platform availability and active company settings",
)
async def get_ai_status(
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AIStatusResponse:
    """Return non-secret AI capability metadata and company limits for the active tenant."""
    summary_payload = await supabase.get_company_ai_usage_summary(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    company_settings = CompanyAISettingsResponse.model_validate(
        summary_payload.get("settings") or {}
    )
    unavailable_reason = settings.ai_unavailable_reason
    if unavailable_reason is None and not company_settings.is_ai_enabled:
        unavailable_reason = "AI features are paused for this company."

    return AIStatusResponse(
        ai_enabled=settings.ai_enabled,
        provider_configured=settings.is_ai_provider_configured,
        available=settings.is_ai_available,
        company_available=settings.is_ai_available and company_settings.is_ai_enabled,
        unavailable_reason=unavailable_reason,
        provider=settings.ai_provider,
        generation_model=settings.ai_generation_model,
        embedding_model=settings.ai_embedding_model,
        request_timeout_seconds=settings.ai_request_timeout_seconds,
        total_timeout_seconds=settings.ai_total_timeout_seconds,
        max_retries=settings.ai_max_retries,
        max_input_tokens=settings.ai_max_input_tokens,
        max_output_tokens=settings.ai_max_output_tokens,
        max_response_bytes=settings.ai_max_response_bytes,
        settings=company_settings,
    )


@router.get(
    "/usage",
    response_model=AIUsageResponse,
    summary="Get active company monthly AI usage summary and sanitized logs",
)
async def get_ai_usage(
    limit: int = Query(default=20, ge=1, le=50),
    tenant: TenantContext = Depends(get_tenant_context),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> AIUsageResponse:
    """Return current billing-period usage counters, limits, and sanitized request telemetry."""
    summary_payload = await supabase.get_company_ai_usage_summary(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    recent_rows = await supabase.list_ai_usage_logs(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
        limit=limit,
    )
    return AIUsageResponse(
        settings=CompanyAISettingsResponse.model_validate(summary_payload["settings"]),
        summary=AIUsageSummaryResponse.model_validate(summary_payload["summary"]),
        recent_logs=[AIUsageLogEntryResponse.model_validate(row) for row in recent_rows],
    )


@router.patch(
    "/settings",
    response_model=CompanyAISettingsResponse,
    summary="Update company AI enablement and usage limits (owner/admin only)",
)
async def update_ai_settings(
    payload: CompanyAISettingsUpdateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CompanyAISettingsResponse:
    """Update active company AI enablement and concurrency/monthly quota settings."""
    fields_set = payload.model_fields_set
    if not fields_set:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No AI setting fields provided to update.",
        )

    current_payload = await supabase.get_company_ai_usage_summary(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    current = CompanyAISettingsResponse.model_validate(current_payload["settings"])

    next_enabled = (
        payload.is_ai_enabled
        if payload.is_ai_enabled is not None
        else current.is_ai_enabled
    )
    next_req_limit = (
        payload.monthly_request_limit
        if payload.monthly_request_limit is not None
        else current.monthly_request_limit
    )
    if payload.clear_monthly_token_limit:
        next_tok_limit = None
    elif "monthly_token_limit" in fields_set:
        next_tok_limit = payload.monthly_token_limit
    else:
        next_tok_limit = current.monthly_token_limit

    next_conc_limit = (
        payload.max_concurrent_requests
        if payload.max_concurrent_requests is not None
        else current.max_concurrent_requests
    )

    updated = await supabase.upsert_company_ai_settings_rpc(
        company_id=tenant.company_id,
        is_ai_enabled=next_enabled,
        monthly_request_limit=next_req_limit,
        monthly_token_limit=next_tok_limit,
        max_concurrent_requests=next_conc_limit,
        access_token=tenant.user.access_token,
    )
    return CompanyAISettingsResponse.model_validate(updated)


@router.post(
    "/smoke-test",
    response_model=AISmokeTestResponse,
    summary="Execute a controlled synthetic AI provider connectivity smoke test (owner/admin only)",
)
async def run_ai_smoke_test(
    tenant: TenantContext = Depends(require_company_admin),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
    provider: AIProvider = Depends(get_ai_provider),
) -> AISmokeTestResponse:
    """Verify structured JSON generation connectivity using a fixed synthetic payload with zero customer/company data."""
    executor = ReliableAIExecutor(
        settings=settings,
        provider=provider,
        supabase=supabase,
    )
    request = AITextRequest(
        prompt=(
            "Return the connectivity smoke-test verification JSON with "
            "status='ok', domain='electrical_contracting', echo_code='WQ-PING', schema_version=1."
        ),
        system_instruction="You are verifying WireQuote backend structured JSON connectivity.",
        temperature=0.0,
        max_output_tokens=512,
        max_response_bytes=4096,
        thinking_level="low",
    )
    try:
        result = await executor.generate_structured(
            tenant=tenant,
            request=request,
            schema_model=AISmokeTestSchema,
            operation_type="smoke_test",
        )
    except AIError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.message,
        ) from exc

    return AISmokeTestResponse(
        status="ok",
        provider=result.provider,
        model=result.model,
        duration_ms=result.duration_ms,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
        total_tokens=result.usage.total_tokens,
        estimated_cost_usd=result.usage.estimated_cost_usd,
        parsed=result.parsed,
    )


@router.get(
    "/models/verify",
    response_model=AIModelVerificationResponse,
    summary="Verify configured generation and embedding model availability via free metadata lookup (owner/admin only)",
)
async def verify_configured_ai_models(
    _tenant: TenantContext = Depends(require_company_admin),
    settings: Settings = Depends(get_settings),
    provider: AIProvider = Depends(get_ai_provider),
) -> AIModelVerificationResponse:
    """Verify configured models exist and support generateContent/embedContent without paid generation calls."""
    if not settings.ai_enabled or not settings.is_ai_provider_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=settings.ai_unavailable_reason or "AI is unavailable.",
        )
    try:
        models = await provider.verify_models(
            generation_model=settings.ai_generation_model,
            embedding_model=settings.ai_embedding_model,
        )
    except AIError as exc:
        raise HTTPException(status_code=exc.http_status, detail=exc.message) from exc

    return AIModelVerificationResponse(
        provider=settings.ai_provider,
        models=models,
    )
