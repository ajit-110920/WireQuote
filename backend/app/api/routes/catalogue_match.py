"""Tenant-scoped API routes for Intelligent Catalogue Matching (Milestone 4.3)."""

from fastapi import APIRouter, Depends

from app.api.routes.ai import get_ai_provider
from app.core.config import Settings, get_settings
from app.core.tenant import TenantContext, get_tenant_context, require_quotation_editor
from app.schemas.catalogue_match import (
    CatalogueMatchBatchResponse,
    CatalogueMatchRequest,
    CatalogueMatchStatusResponse,
    CatalogueReindexRequest,
    CatalogueReindexResponse,
)
from app.services.ai.base import AIProvider
from app.services.catalogue_matching import (
    get_catalogue_matching_status,
    match_catalogue_requirements,
    reindex_catalogue_embeddings,
)
from app.services.supabase_rest import SupabaseRestClient, get_supabase_rest_client

router = APIRouter(prefix="/catalogue/match", tags=["catalogue-matching"])


@router.get(
    "/status",
    response_model=CatalogueMatchStatusResponse,
    summary="Inspect active catalogue embedding index coverage and AI matching readiness",
)
async def catalogue_match_status(
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CatalogueMatchStatusResponse:
    return await get_catalogue_matching_status(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
    )


@router.post(
    "",
    response_model=CatalogueMatchBatchResponse,
    summary="Match single or batched electrical requirements against company materials & services",
)
async def match_catalogue_items(
    payload: CatalogueMatchRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    provider: AIProvider | None = Depends(get_ai_provider),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CatalogueMatchBatchResponse:
    return await match_catalogue_requirements(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        provider=provider,
        items=payload.items,
        use_semantic=payload.use_semantic,
        include_historical_context=payload.include_historical_context,
        max_candidates=payload.max_candidates,
    )


@router.post(
    "/reindex",
    response_model=CatalogueReindexResponse,
    summary="Incrementally embed unindexed or updated active company catalogue items",
)
async def reindex_catalogue_items(
    payload: CatalogueReindexRequest | None = None,
    tenant: TenantContext = Depends(require_quotation_editor),
    settings: Settings = Depends(get_settings),
    provider: AIProvider | None = Depends(get_ai_provider),
    supabase: SupabaseRestClient = Depends(get_supabase_rest_client),
) -> CatalogueReindexResponse:
    req = payload or CatalogueReindexRequest()
    return await reindex_catalogue_embeddings(
        supabase=supabase,
        tenant=tenant,
        settings=settings,
        provider=provider,
        batch_limit=req.batch_limit,
        force_all=req.force_all,
    )
