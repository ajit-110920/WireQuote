"""Reusable Intelligent Catalogue Matching Engine (Milestone 4.3)."""

from app.services.catalogue_matching.matcher import (
    CatalogueRecord,
    build_catalogue_embedding_text,
    compute_catalogue_content_sha256,
    get_catalogue_matching_status,
    match_catalogue_requirements,
    reindex_catalogue_embeddings,
)
from app.services.catalogue_matching.specs import (
    ElectricalSpecProfile,
    classify_query_intent,
    compare_electrical_profiles,
    evaluate_unit_compatibility,
    extract_electrical_profile,
    normalize_catalogue_text,
)

__all__ = [
    "CatalogueRecord",
    "ElectricalSpecProfile",
    "build_catalogue_embedding_text",
    "classify_query_intent",
    "compare_electrical_profiles",
    "compute_catalogue_content_sha256",
    "evaluate_unit_compatibility",
    "extract_electrical_profile",
    "get_catalogue_matching_status",
    "match_catalogue_requirements",
    "normalize_catalogue_text",
    "reindex_catalogue_embeddings",
]
