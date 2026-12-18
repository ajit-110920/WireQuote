-- WireQuote Phase 4, Milestone 4.2 — Migration 0018:
-- Corrective runtime fix for public.hybrid_search_historical_chunks.
-- Apply order: after 0017_historical_worker_ai_usage_completion_fix.sql.
--
-- Root cause:
--   In migration 0016, the `eligible` CTE projects `vec_similarity`, while the final
--   SELECT outputs JSON key `'vector_similarity', s.vec_similarity`. Two ORDER BY
--   clauses inside hybrid_search_historical_chunks erroneously referenced the
--   nonexistent column `vector_similarity` (`s.vector_similarity` inside jsonb_agg
--   and `vector_similarity` in the `FROM scored` subquery), triggering SQLSTATE 42703.
--
--   Additionally, `ORDER BY el.vec_similarity DESC` inside the `ranked` CTE lacked
--   `NULLS LAST`, allowing chunks without embeddings (`vec_similarity IS NULL`) to
--   sort before valid embedded chunks and displace vector_rank values.
--
-- Fix:
--   1. Preserve exact function signature, return type, security/RLS boundaries,
--      response JSON keys (`vector_similarity`), RRF weights, filters, and ordering.
--   2. Fix both ORDER BY clauses to reference `s.vec_similarity` / `vec_similarity`.
--   3. Add `NULLS LAST` to `vector_rank` window ordering and ignore blank array items
--      when scanning `p_exact_terms`.

BEGIN;

CREATE OR REPLACE FUNCTION public.hybrid_search_historical_chunks(
    p_company_id uuid,
    p_query_text text DEFAULT '',
    p_exact_terms text[] DEFAULT '{}'::text[],
    p_query_embedding_text text DEFAULT NULL,
    p_embedding_config_version text DEFAULT 'gemini-embedding-001:d1536:l2:v1',
    p_date_from date DEFAULT NULL,
    p_date_to date DEFAULT NULL,
    p_chunk_types text[] DEFAULT NULL,
    p_review_statuses text[] DEFAULT NULL,
    p_limit integer DEFAULT 15,
    p_rrf_k integer DEFAULT 60
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_limit integer := LEAST(50, GREATEST(1, COALESCE(p_limit, 15)));
    v_rrf_k integer := GREATEST(1, COALESCE(p_rrf_k, 60));
    v_query text := pg_catalog.btrim(COALESCE(p_query_text, ''));
    v_tsq tsquery;
    v_vec_text text := NULLIF(pg_catalog.btrim(COALESCE(p_query_embedding_text, '')), '');
    v_exact_terms text[] := COALESCE(
        ARRAY(
            SELECT pg_catalog.btrim(t.term)
            FROM pg_catalog.unnest(COALESCE(p_exact_terms, '{}'::text[])) AS t(term)
            WHERE NULLIF(pg_catalog.btrim(COALESCE(t.term, '')), '') IS NOT NULL
        ),
        '{}'::text[]
    );
    v_rows jsonb;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Cross-tenant historical search denied.' USING ERRCODE = '42501';
    END IF;

    IF v_query <> '' THEN
        v_tsq := pg_catalog.websearch_to_tsquery('english', v_query);
    END IF;

    WITH eligible AS (
        SELECT
            c.id AS chunk_id,
            c.document_id,
            d.title AS document_title,
            COALESCE(c.document_date, d.document_date) AS document_date,
            c.currency_code,
            d.source_reference,
            c.item_id,
            c.chunk_type,
            c.source_locator,
            c.page_number,
            c.section_title,
            c.normalized_content,
            c.exact_codes,
            c.review_status,
            c.metadata,
            CASE
                WHEN v_tsq IS NOT NULL AND c.fts_tsv @@ v_tsq
                    THEN pg_catalog.ts_rank_cd(c.fts_tsv, v_tsq)::double precision
                ELSE 0.0
            END AS fts_score,
            CASE
                WHEN pg_catalog.array_length(v_exact_terms, 1) IS NOT NULL
                    THEN (
                        SELECT COUNT(*)::double precision
                        FROM pg_catalog.unnest(v_exact_terms) t(term)
                        WHERE t.term = ANY(c.exact_codes)
                           OR pg_catalog.lower(c.normalized_content) LIKE ('%' || pg_catalog.lower(t.term) || '%')
                    )
                ELSE 0.0
            END AS exact_score,
            CASE
                WHEN v_vec_text IS NOT NULL AND e.embedding IS NOT NULL
                    THEN (1.0 - (e.embedding OPERATOR(extensions.<=>) (v_vec_text::extensions.vector(1536))))::double precision
                ELSE NULL
            END AS vec_similarity
        FROM public.historical_document_chunks c
        JOIN public.historical_documents d
          ON d.company_id = c.company_id AND d.id = c.document_id
        LEFT JOIN public.historical_chunk_embeddings e
          ON e.chunk_id = c.id
         AND e.company_id = c.company_id
         AND e.embedding_config_version = p_embedding_config_version
        WHERE c.company_id = p_company_id
          AND d.company_id = p_company_id
          AND d.is_active = true
          AND d.review_status <> 'rejected'
          AND (p_date_from IS NULL OR COALESCE(c.document_date, d.document_date) >= p_date_from)
          AND (p_date_to IS NULL OR COALESCE(c.document_date, d.document_date) <= p_date_to)
          AND (p_chunk_types IS NULL OR pg_catalog.array_length(p_chunk_types, 1) IS NULL OR c.chunk_type = ANY(p_chunk_types))
          AND (p_review_statuses IS NULL OR pg_catalog.array_length(p_review_statuses, 1) IS NULL OR c.review_status = ANY(p_review_statuses))
    ),
    ranked AS (
        SELECT
            el.*,
            CASE WHEN el.fts_score > 0 THEN ROW_NUMBER() OVER (ORDER BY el.fts_score DESC, el.chunk_id) ELSE NULL END AS fts_rank,
            CASE WHEN el.exact_score > 0 THEN ROW_NUMBER() OVER (ORDER BY el.exact_score DESC, el.chunk_id) ELSE NULL END AS exact_rank,
            CASE WHEN el.vec_similarity IS NOT NULL THEN ROW_NUMBER() OVER (ORDER BY el.vec_similarity DESC NULLS LAST, el.chunk_id) ELSE NULL END AS vector_rank
        FROM eligible el
        WHERE el.fts_score > 0
           OR el.exact_score > 0
           OR el.vec_similarity IS NOT NULL
           OR (v_tsq IS NULL AND v_vec_text IS NULL AND pg_catalog.array_length(v_exact_terms, 1) IS NULL)
    ),
    scored AS (
        SELECT
            r.*,
            (
                COALESCE(1.0 / (v_rrf_k + r.fts_rank), 0.0)
                + COALESCE(1.4 / (v_rrf_k + r.exact_rank), 0.0)
                + COALESCE(1.0 / (v_rrf_k + r.vector_rank), 0.0)
            )::double precision AS rrf_score
        FROM ranked r
    )
    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'chunk_id', s.chunk_id,
                'document_id', s.document_id,
                'document_title', s.document_title,
                'document_date', s.document_date,
                'currency_code', s.currency_code,
                'source_reference', s.source_reference,
                'item_id', s.item_id,
                'chunk_type', s.chunk_type,
                'source_locator', s.source_locator,
                'page_number', s.page_number,
                'section_title', s.section_title,
                'normalized_content', s.normalized_content,
                'exact_codes', s.exact_codes,
                'review_status', s.review_status,
                'metadata', s.metadata,
                'fts_rank', s.fts_rank,
                'exact_rank', s.exact_rank,
                'vector_rank', s.vector_rank,
                'vector_similarity', s.vec_similarity,
                'rrf_score', s.rrf_score
            )
            ORDER BY s.rrf_score DESC, s.vec_similarity DESC NULLS LAST, s.chunk_id
        ),
        '[]'::jsonb
    )
    INTO v_rows
    FROM (
        SELECT *
        FROM scored
        ORDER BY rrf_score DESC, vec_similarity DESC NULLS LAST, chunk_id
        LIMIT v_limit
    ) s;

    RETURN v_rows;
END;
$$;

REVOKE ALL ON FUNCTION public.hybrid_search_historical_chunks(uuid, text, text[], text, text, date, date, text[], text[], integer, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.hybrid_search_historical_chunks(uuid, text, text[], text, text, date, date, text[], text[], integer, integer) TO authenticated;

COMMIT;
