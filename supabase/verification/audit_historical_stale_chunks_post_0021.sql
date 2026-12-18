-- WireQuote Phase 4, Milestone 4.2 — Read-Only Post-0021 Stale Chunk & Embedding Audit
-- Execute manually in Supabase Dashboard SQL Editor to inspect whether any historical
-- documents edited BEFORE migration 0021 still retain outdated chunks or embeddings.
-- Strictly read-only (zero INSERT, UPDATE, or DELETE statements).

SELECT
    d.company_id,
    d.id AS document_id,
    d.title,
    d.review_status,
    d.indexing_status,
    e.extraction_method,
    e.updated_at AS extraction_updated_at,
    COUNT(DISTINCT c.id) AS total_chunks,
    COUNT(DISTINCT c.id) FILTER (WHERE c.item_id IS NULL AND c.chunk_type IN ('material_item', 'labour_service_item')) AS orphaned_item_chunks,
    COUNT(DISTINCT emb.id) AS total_embeddings,
    MAX(c.updated_at) AS latest_chunk_updated_at
FROM public.historical_documents d
JOIN public.historical_quotation_extractions e
  ON e.company_id = d.company_id AND e.document_id = d.id
LEFT JOIN public.historical_document_chunks c
  ON c.company_id = d.company_id AND c.document_id = d.id
LEFT JOIN public.historical_chunk_embeddings emb
  ON emb.company_id = c.company_id AND emb.chunk_id = c.id
GROUP BY
    d.company_id,
    d.id,
    d.title,
    d.review_status,
    d.indexing_status,
    e.extraction_method,
    e.updated_at
HAVING (
    COUNT(DISTINCT c.id) > 0
    AND (
        e.extraction_method = 'human_edited'
        AND MAX(c.created_at) < e.updated_at
    )
)
   OR COUNT(DISTINCT c.id) FILTER (WHERE c.item_id IS NULL AND c.chunk_type IN ('material_item', 'labour_service_item')) > 0
   OR BOOL_OR(c.review_status IS DISTINCT FROM d.review_status)
ORDER BY e.updated_at DESC NULLS LAST;
