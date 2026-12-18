"""Tenant-scoped Hybrid Search combining FTS, exact electrical spec matching, and pgvector cosine RRF."""

import logging
from typing import Any

from fastapi import HTTPException

from app.core.config import Settings
from app.core.tenant import TenantContext
from app.services.ai.base import AIProvider
from app.services.ai.executor import ReliableAIExecutor
from app.services.ai.models import AIEmbeddingRequest, AIError
from app.services.historical.chunking import (
    format_pgvector_literal,
    l2_normalize_vector,
)
from app.services.historical.extractor import extract_electrical_spec_tokens
from app.services.supabase_rest import SupabaseRestClient

logger = logging.getLogger(__name__)


async def hybrid_search_historical(
    *,
    supabase: SupabaseRestClient,
    tenant: TenantContext,
    settings: Settings,
    provider: AIProvider | None,
    query_text: str,
    use_semantic: bool = True,
    date_from: str | None = None,
    date_to: str | None = None,
    chunk_types: list[str] | None = None,
    review_statuses: list[str] | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """Execute tenant-scoped hybrid search with spec token preservation and clear review labels."""
    cleaned_query = query_text.strip()
    exact_terms = extract_electrical_spec_tokens(cleaned_query)

    query_vec_literal: str | None = None
    semantic_used = False
    semantic_notice: str | None = None

    if use_semantic and cleaned_query and provider is not None and settings.is_ai_available:
        try:
            executor = ReliableAIExecutor(
                settings=settings,
                provider=provider,
                supabase=supabase,
            )
            emb_resp = await executor.generate_embeddings(
                tenant=tenant,
                request=AIEmbeddingRequest(
                    contents=[cleaned_query],
                    output_dimensionality=settings.historical_embedding_dimensions,
                    task_type="RETRIEVAL_QUERY",
                ),
            )
            if emb_resp.embeddings:
                normed = l2_normalize_vector(emb_resp.embeddings[0])
                query_vec_literal = format_pgvector_literal(normed)
                semantic_used = True
        except (AIError, HTTPException) as exc:
            detail = getattr(exc, "detail", None) or getattr(exc, "message", str(exc))
            semantic_notice = f"Semantic vector search skipped ({detail}); using full-text and specification matching."
            logger.info("Hybrid search falling back to keyword/exact mode: %s", detail)
    elif use_semantic and not settings.is_ai_available:
        semantic_notice = "Semantic vector search unavailable (AI disabled/unconfigured); using full-text and specification matching."

    raw_rows = await supabase.hybrid_search_historical_chunks_rpc(
        company_id=tenant.company_id,
        query_text=cleaned_query,
        exact_terms=exact_terms,
        query_embedding_text=query_vec_literal,
        embedding_config_version=settings.historical_embedding_config_version,
        date_from=date_from,
        date_to=date_to,
        chunk_types=chunk_types,
        review_statuses=review_statuses,
        limit=limit,
        rrf_k=60,
        access_token=tenant.user.access_token,
    )

    results: list[dict[str, Any]] = []
    for row in raw_rows:
        review_state = str(row.get("review_status") or "unreviewed")
        is_approved = review_state == "approved"
        signals: list[str] = []
        if row.get("exact_rank") is not None:
            signals.append("exact_spec")
        if row.get("fts_rank") is not None:
            signals.append("full_text")
        if row.get("vector_rank") is not None:
            signals.append("semantic_vector")

        results.append(
            {
                **row,
                "matched_signals": signals,
                "is_trusted_approved": is_approved,
                "unreviewed_warning": (
                    None
                    if is_approved
                    else f"Unreviewed historical evidence ({review_state}) — verify before quoting."
                ),
            }
        )

    return {
        "query": cleaned_query,
        "exact_terms": exact_terms,
        "semantic_search_used": semantic_used,
        "semantic_notice": semantic_notice,
        "embedding_config_version": settings.historical_embedding_config_version,
        "total": len(results),
        "results": results,
    }
