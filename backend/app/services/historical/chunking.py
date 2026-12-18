"""Structure-aware chunking, L2 vector normalization, and versioned embeddings for historical quotations."""

from dataclasses import dataclass, field
from datetime import date
import math
from typing import Any, Awaitable, Callable
from uuid import UUID

from app.services.ai.models import AIEmbeddingRequest
from app.services.historical.extractor import extract_electrical_spec_tokens
from app.services.historical.structured_parser import (
    HistoricalExtractedItemPayload,
    HistoricalExtractionPayload,
    redact_pii_for_ai,
)

DEFAULT_EMBEDDING_DIMENSIONS = 1536
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_CONFIG_VERSION = "gemini-embedding-001:d1536:l2:v1"


def l2_normalize_vector(values: list[float]) -> list[float]:
    """L2-normalize truncated gemini-embedding-001 vectors before cosine persistence/search."""
    norm = math.sqrt(sum(v * v for v in values))
    if norm <= 0.0:
        return values
    return [float(v / norm) for v in values]


def format_pgvector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{v:.8f}" for v in values) + "]"


@dataclass(slots=True)
class HistoricalChunkPayload:
    chunk_index: int
    chunk_type: str
    source_locator: str
    page_number: int | None
    section_title: str | None
    normalized_content: str
    exact_codes: list[str]
    metadata: dict[str, Any] = field(default_factory=dict)
    document_date: date | None = None
    currency_code: str = "INR"
    item_id: UUID | None = None
    embedding_vector: list[float] | None = None
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS
    embedding_config_version: str = DEFAULT_EMBEDDING_CONFIG_VERSION
    task_type: str = "RETRIEVAL_DOCUMENT"

    def to_rpc_dict(self) -> dict[str, Any]:
        return {
            "item_id": str(self.item_id) if self.item_id else None,
            "chunk_index": self.chunk_index,
            "chunk_type": self.chunk_type,
            "source_locator": self.source_locator,
            "page_number": self.page_number,
            "section_title": self.section_title,
            "normalized_content": self.normalized_content,
            "exact_codes": self.exact_codes,
            "metadata": self.metadata,
            "document_date": self.document_date.isoformat() if self.document_date else None,
            "currency_code": self.currency_code,
            "embedding_text": (
                format_pgvector_literal(self.embedding_vector)
                if self.embedding_vector is not None
                else None
            ),
            "embedding_model": self.embedding_model,
            "embedding_dimensions": self.embedding_dimensions,
            "embedding_config_version": self.embedding_config_version,
            "task_type": self.task_type,
            "is_normalized": True,
        }


def _format_item_chunk_text(item: HistoricalExtractedItemPayload) -> str:
    parts = [f"[{item.item_category}] {item.description}"]
    if item.brand:
        parts.append(f"Brand: {item.brand}")
    if item.model_number:
        parts.append(f"Model: {item.model_number}")
    if item.technical_specs and item.technical_specs != item.description:
        parts.append(f"Specs: {item.technical_specs}")
    qty = str(item.quantity_normalized) if item.quantity_normalized is not None else (item.quantity_raw or "Unknown")
    unit = item.unit_normalized or item.unit_raw or ""
    rate = (
        f"{item.unit_rate_normalized:.2f}"
        if item.unit_rate_normalized is not None
        else (item.unit_rate_raw or "Unknown")
    )
    parts.append(f"Qty: {qty} {unit}".strip())
    parts.append(f"Unit Rate: {item.currency_code} {rate}")
    if item.line_amount_normalized is not None:
        parts.append(f"Amount: {item.currency_code} {item.line_amount_normalized:.2f}")
    text = " | ".join(parts)
    scrubbed, _ = redact_pii_for_ai(text)
    return scrubbed[:7500]


def build_historical_chunks(
    *,
    document_title: str,
    extraction: HistoricalExtractionPayload,
    persisted_item_ids: list[UUID | None] | None = None,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    embedding_dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
    embedding_config_version: str = DEFAULT_EMBEDDING_CONFIG_VERSION,
) -> list[HistoricalChunkPayload]:
    """Build structure-aware semantic chunks keeping descriptions, rates, quantities, and specs together."""
    chunks: list[HistoricalChunkPayload] = []
    doc_date = extraction.quotation_date_normalized
    curr = extraction.currency_normalized or "INR"

    overview_parts = [f"Title: {document_title}"]
    if extraction.quotation_reference_raw:
        overview_parts.append(f"Reference: {extraction.quotation_reference_raw}")
    if doc_date:
        overview_parts.append(f"Date: {doc_date.isoformat()}")
    overview_parts.append(f"Currency: {curr}")
    if extraction.project_description:
        overview_parts.append(f"Project: {extraction.project_description}")
    if extraction.quoted_total_normalized is not None:
        overview_parts.append(f"Quoted Total: {curr} {extraction.quoted_total_normalized:.2f}")
    overview_text, _ = redact_pii_for_ai(" | ".join(overview_parts))
    overview_codes = extract_electrical_spec_tokens(overview_text)

    chunks.append(
        HistoricalChunkPayload(
            chunk_index=len(chunks),
            chunk_type="quotation_overview",
            source_locator="Document Overview",
            page_number=1,
            section_title="Quotation Overview",
            normalized_content=overview_text,
            exact_codes=overview_codes,
            metadata={
                "quotation_reference_raw": extraction.quotation_reference_raw,
                "quoted_total": str(extraction.quoted_total_normalized) if extraction.quoted_total_normalized is not None else None,
            },
            document_date=doc_date,
            currency_code=curr,
            embedding_model=embedding_model,
            embedding_dimensions=embedding_dimensions,
            embedding_config_version=embedding_config_version,
        )
    )

    # Item chunks (never separate description from qty, unit, rate, or technical specs)
    for idx, item in enumerate(extraction.items):
        item_id = persisted_item_ids[idx] if persisted_item_ids and idx < len(persisted_item_ids) else None
        chunk_text = _format_item_chunk_text(item)
        codes = list(dict.fromkeys(item.normalized_spec_tokens + extract_electrical_spec_tokens(chunk_text)))
        if item.model_number:
            mcode = item.model_number.strip().lower()
            if mcode and mcode not in codes:
                codes.append(mcode)
        chunks.append(
            HistoricalChunkPayload(
                chunk_index=len(chunks),
                chunk_type="labour_service_item" if item.item_category == "labour_service" else "material_item",
                source_locator=item.source_locator or f"Line {idx + 1}",
                page_number=item.page_number,
                section_title=item.brand or ("Labour & Service" if item.item_category == "labour_service" else "Material Item"),
                normalized_content=chunk_text,
                exact_codes=codes,
                metadata={
                    "item_category": item.item_category,
                    "brand": item.brand,
                    "model_number": item.model_number,
                    "unit": item.unit_normalized or item.unit_raw,
                    "quantity": str(item.quantity_normalized) if item.quantity_normalized is not None else item.quantity_raw,
                    "unit_rate": str(item.unit_rate_normalized) if item.unit_rate_normalized is not None else item.unit_rate_raw,
                    "provenance": item.provenance,
                },
                document_date=doc_date,
                currency_code=item.currency_code or curr,
                item_id=item_id,
                embedding_model=embedding_model,
                embedding_dimensions=embedding_dimensions,
                embedding_config_version=embedding_config_version,
            )
        )

    # Commercial terms chunk
    term_bits: list[str] = []
    if extraction.payment_terms:
        term_bits.append(f"Payment Terms: {extraction.payment_terms}")
    if extraction.requested_advance_raw:
        term_bits.append(f"Requested Advance: {extraction.requested_advance_raw}")
    if extraction.tax_info_raw:
        term_bits.append(f"Tax Info: {extraction.tax_info_raw}")
    if extraction.commercial_terms:
        term_bits.append("Commercial Terms: " + "; ".join(extraction.commercial_terms))
    if term_bits:
        terms_text, _ = redact_pii_for_ai(" | ".join(term_bits))
        chunks.append(
            HistoricalChunkPayload(
                chunk_index=len(chunks),
                chunk_type="commercial_terms",
                source_locator="Commercial Terms",
                page_number=None,
                section_title="Commercial Terms",
                normalized_content=terms_text[:7500],
                exact_codes=extract_electrical_spec_tokens(terms_text),
                metadata={"tax_info_raw": extraction.tax_info_raw},
                document_date=doc_date,
                currency_code=curr,
                embedding_model=embedding_model,
                embedding_dimensions=embedding_dimensions,
                embedding_config_version=embedding_config_version,
            )
        )

    return chunks


async def embed_historical_chunks(
    *,
    chunks: list[HistoricalChunkPayload],
    embed_caller: Callable[[AIEmbeddingRequest], Awaitable[Any]],
    output_dimensionality: int = DEFAULT_EMBEDDING_DIMENSIONS,
    batch_size: int = 20,
) -> None:
    """Populate L2-normalized embedding vectors on chunks in deterministic batches."""
    if not chunks:
        return

    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        req = AIEmbeddingRequest(
            contents=[c.normalized_content for c in batch],
            output_dimensionality=output_dimensionality,
            task_type="RETRIEVAL_DOCUMENT",
        )
        resp = await embed_caller(req)
        for chunk, vec in zip(batch, resp.embeddings, strict=True):
            chunk.embedding_vector = l2_normalize_vector(vec)
            chunk.embedding_dimensions = len(chunk.embedding_vector)
            chunk.embedding_model = resp.model
