"""Multi-tenant Intelligent Rate Suggestions API routes (Milestone 4.5)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.tenant import TenantContext, require_company_admin, require_quotation_editor
from app.schemas.rate_suggestion import (
    RateFeedbackRequest,
    RateFeedbackResponse,
    RateSettingsResponse,
    RateSettingsUpdateRequest,
    RateSuggestionBatchRequest,
    RateSuggestionBatchResponse,
)
from app.services.rate_suggestions import generate_rate_suggestions
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/rates", tags=["rate-suggestions"])


@router.post(
    "/suggest",
    response_model=RateSuggestionBatchResponse,
    summary="Generate deterministic, explainable selling rate suggestions for one or more quotation items",
)
async def suggest_rates(
    payload: RateSuggestionBatchRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> RateSuggestionBatchResponse:
    return await generate_rate_suggestions(
        request=payload,
        tenant=tenant,
        supabase=supabase,
    )


@router.post(
    "/feedback",
    response_model=RateFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record user decision on a rate suggestion (isolated from rate evidence)",
)
async def record_feedback(
    payload: RateFeedbackRequest,
    tenant: TenantContext = Depends(require_quotation_editor),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> RateFeedbackResponse:
    fid = await supabase.record_rate_suggestion_feedback(
        company_id=tenant.company_id,
        quotation_id=payload.quotation_id,
        item_type=payload.item_type,
        catalogue_item_id=payload.catalogue_item_id,
        decision=payload.decision,
        suggested_rate=payload.suggested_rate,
        chosen_rate=payload.chosen_rate,
        currency_code=payload.currency_code,
        confidence_category=payload.confidence_category,
        evidence_count=payload.evidence_count,
        access_token=tenant.user.access_token,
    )
    return RateFeedbackResponse(id=UUID(str(fid)))


@router.get(
    "/settings",
    response_model=RateSettingsResponse,
    summary="Get confidential company target margin & staleness settings (owner/admin only)",
)
async def get_rate_settings(
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> RateSettingsResponse:
    row = await supabase.get_company_rate_settings(
        company_id=tenant.company_id,
        access_token=tenant.user.access_token,
    )
    if not isinstance(row, dict):
        return RateSettingsResponse(company_id=tenant.company_id)
    return RateSettingsResponse(
        company_id=tenant.company_id,
        target_gross_margin_pct=row.get("target_gross_margin_pct"),
        stale_evidence_days=int(row.get("stale_evidence_days") or 365),
        updated_at=row.get("updated_at"),
    )


@router.patch(
    "/settings",
    response_model=RateSettingsResponse,
    summary="Update confidential company target margin & staleness settings (owner/admin only)",
)
async def update_rate_settings(
    payload: RateSettingsUpdateRequest,
    tenant: TenantContext = Depends(require_company_admin),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> RateSettingsResponse:
    row: dict[str, Any] | None = await supabase.upsert_company_rate_settings(
        company_id=tenant.company_id,
        target_gross_margin_pct=payload.target_gross_margin_pct,
        stale_evidence_days=payload.stale_evidence_days,
        access_token=tenant.user.access_token,
    )
    if not isinstance(row, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to update company rate settings.",
        )
    return RateSettingsResponse(
        company_id=tenant.company_id,
        target_gross_margin_pct=row.get("target_gross_margin_pct"),
        stale_evidence_days=int(row.get("stale_evidence_days") or 365),
        updated_at=row.get("updated_at"),
    )
