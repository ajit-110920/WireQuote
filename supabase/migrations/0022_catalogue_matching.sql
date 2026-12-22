-- WireQuote Phase 4, Milestone 4.3 — Migration 0022:
-- Tenant-Scoped Catalogue Item Embeddings Cache, Automatic Change/Archive Invalidation Triggers,
-- Batch Upsert RPC, and Batched HNSW Cosine Similarity Search RPC for Intelligent Catalogue Matching.
-- Apply order: after 0021_historical_review_chunk_invalidation.sql.
-- Note: Never stores or indexes confidential purchase_price (material_costs) or cost_price (service_costs).

BEGIN;

-- =============================================================================
-- 1. Catalogue Item Embeddings Cache Table (Company-Scoped, Non-Cost Metadata)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.catalogue_item_embeddings (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    item_type text NOT NULL CHECK (item_type IN ('material', 'service')),
    item_id uuid NOT NULL,
    content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    embedding extensions.vector(1536) NOT NULL,
    embedding_model text NOT NULL DEFAULT 'gemini-embedding-001'
        CHECK (pg_catalog.char_length(pg_catalog.btrim(embedding_model)) BETWEEN 1 AND 120),
    embedding_dimensions integer NOT NULL DEFAULT 1536
        CHECK (embedding_dimensions = 1536),
    embedding_config_version text NOT NULL DEFAULT 'gemini-embedding-001:d1536:l2:v1'
        CHECK (pg_catalog.char_length(pg_catalog.btrim(embedding_config_version)) BETWEEN 1 AND 120),
    task_type text NOT NULL DEFAULT 'RETRIEVAL_DOCUMENT'
        CHECK (task_type IN ('RETRIEVAL_DOCUMENT', 'SEMANTIC_SIMILARITY')),
    is_normalized boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
    CONSTRAINT uq_catalogue_item_embeddings_item_version
        UNIQUE (company_id, item_type, item_id, embedding_config_version)
);

CREATE INDEX IF NOT EXISTS idx_catalogue_item_embeddings_company_lookup
    ON public.catalogue_item_embeddings (company_id, embedding_config_version, item_type, item_id);

CREATE INDEX IF NOT EXISTS idx_catalogue_item_embeddings_hnsw
    ON public.catalogue_item_embeddings
    USING hnsw (embedding extensions.vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

DROP TRIGGER IF EXISTS trg_catalogue_item_embeddings_updated_at ON public.catalogue_item_embeddings;
CREATE TRIGGER trg_catalogue_item_embeddings_updated_at
    BEFORE UPDATE ON public.catalogue_item_embeddings
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 2. Explicit Grants & Row-Level Security (Read-Only Direct Client Access)
-- =============================================================================
ALTER TABLE public.catalogue_item_embeddings ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.catalogue_item_embeddings FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.catalogue_item_embeddings TO authenticated;

DROP POLICY IF EXISTS catalogue_item_embeddings_select_member ON public.catalogue_item_embeddings;
CREATE POLICY catalogue_item_embeddings_select_member
    ON public.catalogue_item_embeddings
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

-- =============================================================================
-- 3. Automatic Stale-Embedding Invalidation Triggers Across Catalogue Tables
-- =============================================================================
CREATE SCHEMA IF NOT EXISTS private;

CREATE OR REPLACE FUNCTION private._trg_invalidate_material_embeddings()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM public.catalogue_item_embeddings
        WHERE company_id = OLD.company_id
          AND item_type = 'material'
          AND item_id = OLD.id;
        RETURN OLD;
    END IF;

    IF OLD.company_id IS DISTINCT FROM NEW.company_id
       OR OLD.name IS DISTINCT FROM NEW.name
       OR OLD.material_code IS DISTINCT FROM NEW.material_code
       OR OLD.brand IS DISTINCT FROM NEW.brand
       OR OLD.model_number IS DISTINCT FROM NEW.model_number
       OR OLD.specifications IS DISTINCT FROM NEW.specifications
       OR OLD.description IS DISTINCT FROM NEW.description
       OR OLD.category_id IS DISTINCT FROM NEW.category_id
       OR OLD.unit_id IS DISTINCT FROM NEW.unit_id
       OR OLD.hsn_code IS DISTINCT FROM NEW.hsn_code
       OR OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        DELETE FROM public.catalogue_item_embeddings
        WHERE company_id = OLD.company_id
          AND item_type = 'material'
          AND item_id = OLD.id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION private._trg_invalidate_service_embeddings()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM public.catalogue_item_embeddings
        WHERE company_id = OLD.company_id
          AND item_type = 'service'
          AND item_id = OLD.id;
        RETURN OLD;
    END IF;

    IF OLD.company_id IS DISTINCT FROM NEW.company_id
       OR OLD.name IS DISTINCT FROM NEW.name
       OR OLD.service_code IS DISTINCT FROM NEW.service_code
       OR OLD.description IS DISTINCT FROM NEW.description
       OR OLD.category_id IS DISTINCT FROM NEW.category_id
       OR OLD.unit_id IS DISTINCT FROM NEW.unit_id
       OR OLD.sac_code IS DISTINCT FROM NEW.sac_code
       OR OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        DELETE FROM public.catalogue_item_embeddings
        WHERE company_id = OLD.company_id
          AND item_type = 'service'
          AND item_id = OLD.id;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION private._trg_invalidate_material_category_embeddings()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE'
       OR OLD.name IS DISTINCT FROM NEW.name
       OR OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        DELETE FROM public.catalogue_item_embeddings e
        USING public.materials m
        WHERE e.company_id = OLD.company_id
          AND e.item_type = 'material'
          AND e.item_id = m.id
          AND m.company_id = OLD.company_id
          AND m.category_id = OLD.id;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

CREATE OR REPLACE FUNCTION private._trg_invalidate_service_category_embeddings()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE'
       OR OLD.name IS DISTINCT FROM NEW.name
       OR OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        DELETE FROM public.catalogue_item_embeddings e
        USING public.services s
        WHERE e.company_id = OLD.company_id
          AND e.item_type = 'service'
          AND e.item_id = s.id
          AND s.company_id = OLD.company_id
          AND s.category_id = OLD.id;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

CREATE OR REPLACE FUNCTION private._trg_invalidate_unit_embeddings()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE'
       OR OLD.name IS DISTINCT FROM NEW.name
       OR OLD.symbol IS DISTINCT FROM NEW.symbol
       OR OLD.is_active IS DISTINCT FROM NEW.is_active THEN
        DELETE FROM public.catalogue_item_embeddings e
        USING public.materials m
        WHERE e.company_id = OLD.company_id
          AND e.item_type = 'material'
          AND e.item_id = m.id
          AND m.company_id = OLD.company_id
          AND m.unit_id = OLD.id;

        DELETE FROM public.catalogue_item_embeddings e
        USING public.services s
        WHERE e.company_id = OLD.company_id
          AND e.item_type = 'service'
          AND e.item_id = s.id
          AND s.company_id = OLD.company_id
          AND s.unit_id = OLD.id;
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

DROP TRIGGER IF EXISTS trg_materials_invalidate_catalogue_embeddings ON public.materials;
CREATE TRIGGER trg_materials_invalidate_catalogue_embeddings
    AFTER UPDATE OR DELETE ON public.materials
    FOR EACH ROW
    EXECUTE FUNCTION private._trg_invalidate_material_embeddings();

DROP TRIGGER IF EXISTS trg_services_invalidate_catalogue_embeddings ON public.services;
CREATE TRIGGER trg_services_invalidate_catalogue_embeddings
    AFTER UPDATE OR DELETE ON public.services
    FOR EACH ROW
    EXECUTE FUNCTION private._trg_invalidate_service_embeddings();

DROP TRIGGER IF EXISTS trg_material_categories_invalidate_embeddings ON public.material_categories;
CREATE TRIGGER trg_material_categories_invalidate_embeddings
    AFTER UPDATE OR DELETE ON public.material_categories
    FOR EACH ROW
    EXECUTE FUNCTION private._trg_invalidate_material_category_embeddings();

DROP TRIGGER IF EXISTS trg_service_categories_invalidate_embeddings ON public.service_categories;
CREATE TRIGGER trg_service_categories_invalidate_embeddings
    AFTER UPDATE OR DELETE ON public.service_categories
    FOR EACH ROW
    EXECUTE FUNCTION private._trg_invalidate_service_category_embeddings();

DROP TRIGGER IF EXISTS trg_material_units_invalidate_embeddings ON public.material_units;
CREATE TRIGGER trg_material_units_invalidate_embeddings
    AFTER UPDATE OR DELETE ON public.material_units
    FOR EACH ROW
    EXECUTE FUNCTION private._trg_invalidate_unit_embeddings();

-- =============================================================================
-- 4. Authorized Batch Embedding Upsert RPC (Owner / Admin / Estimator Only)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.upsert_catalogue_item_embeddings(
    p_company_id uuid,
    p_items jsonb
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_item jsonb;
    v_item_type text;
    v_item_id uuid;
    v_sha text;
    v_vec_text text;
    v_model text;
    v_config_ver text;
    v_task_type text;
    v_count integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT EXISTS (
        SELECT 1
        FROM public.company_members cm
        WHERE cm.company_id = p_company_id
          AND cm.user_id = v_user_id
          AND cm.role IN ('owner', 'admin', 'estimator')
    ) THEN
        RAISE EXCEPTION 'Only authorized company owners, admins, or estimators may index catalogue embeddings.'
            USING ERRCODE = '42501';
    END IF;

    IF p_items IS NULL OR pg_catalog.jsonb_typeof(p_items) <> 'array' THEN
        RAISE EXCEPTION 'p_items must be a JSON array.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.jsonb_array_length(p_items) > 200 THEN
        RAISE EXCEPTION 'Embedding batch size cannot exceed 200 items per call.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.jsonb_array_length(p_items) = 0 THEN
        RETURN 0;
    END IF;

    FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(p_items)
    LOOP
        v_item_type := NULLIF(pg_catalog.btrim(COALESCE(v_item ->> 'item_type', '')), '');
        IF v_item_type NOT IN ('material', 'service') THEN
            RAISE EXCEPTION 'Invalid catalogue item_type.' USING ERRCODE = '22023';
        END IF;

        v_item_id := (v_item ->> 'item_id')::uuid;
        IF v_item_id IS NULL THEN
            RAISE EXCEPTION 'Catalogue item_id is required.' USING ERRCODE = '22023';
        END IF;
        v_sha := pg_catalog.btrim(COALESCE(v_item ->> 'content_sha256', ''));
        IF v_sha !~ '^[0-9a-f]{64}$' THEN
            RAISE EXCEPTION 'Invalid content_sha256 format.' USING ERRCODE = '22023';
        END IF;

        IF v_item_type = 'material' THEN
            IF NOT EXISTS (
                SELECT 1 FROM public.materials m
                WHERE m.company_id = p_company_id AND m.id = v_item_id
            ) THEN
                RAISE EXCEPTION 'Material % does not belong to company %.', v_item_id, p_company_id
                    USING ERRCODE = '42501';
            END IF;
        ELSE
            IF NOT EXISTS (
                SELECT 1 FROM public.services s
                WHERE s.company_id = p_company_id AND s.id = v_item_id
            ) THEN
                RAISE EXCEPTION 'Service % does not belong to company %.', v_item_id, p_company_id
                    USING ERRCODE = '42501';
            END IF;
        END IF;

        v_vec_text := NULLIF(pg_catalog.btrim(COALESCE(v_item ->> 'embedding_text', '')), '');
        IF v_vec_text IS NULL THEN
            RAISE EXCEPTION 'embedding_text is required.' USING ERRCODE = '22023';
        END IF;
        IF ((v_vec_text::extensions.vector(1536)) OPERATOR(extensions.<=>) (v_vec_text::extensions.vector(1536))) IS DISTINCT FROM 0.0::double precision THEN
            RAISE EXCEPTION 'embedding_text must be a finite non-zero 1536-dim vector.' USING ERRCODE = '22023';
        END IF;
        v_model := COALESCE(NULLIF(pg_catalog.btrim(COALESCE(v_item ->> 'embedding_model', '')), ''), 'gemini-embedding-001');
        v_config_ver := COALESCE(NULLIF(pg_catalog.btrim(COALESCE(v_item ->> 'embedding_config_version', '')), ''), 'gemini-embedding-001:d1536:l2:v1');
        v_task_type := COALESCE(NULLIF(pg_catalog.btrim(COALESCE(v_item ->> 'task_type', '')), ''), 'RETRIEVAL_DOCUMENT');

        IF v_task_type NOT IN ('RETRIEVAL_DOCUMENT', 'SEMANTIC_SIMILARITY') THEN
            RAISE EXCEPTION 'Invalid catalogue embedding task_type.' USING ERRCODE = '22023';
        END IF;

        INSERT INTO public.catalogue_item_embeddings (
            company_id,
            item_type,
            item_id,
            content_sha256,
            embedding,
            embedding_model,
            embedding_dimensions,
            embedding_config_version,
            task_type,
            is_normalized
        ) VALUES (
            p_company_id,
            v_item_type,
            v_item_id,
            v_sha,
            v_vec_text::extensions.vector(1536),
            v_model,
            1536,
            v_config_ver,
            v_task_type,
            true
        )
        ON CONFLICT (company_id, item_type, item_id, embedding_config_version)
        DO UPDATE SET
            content_sha256 = EXCLUDED.content_sha256,
            embedding = EXCLUDED.embedding,
            embedding_model = EXCLUDED.embedding_model,
            task_type = EXCLUDED.task_type,
            is_normalized = EXCLUDED.is_normalized,
            updated_at = pg_catalog.now();

        v_count := v_count + 1;
    END LOOP;

    RETURN v_count;
END;
$$;

-- =============================================================================
-- 5. Batched HNSW Cosine Semantic Candidate Search RPC (All Company Members)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.search_catalogue_item_embeddings(
    p_company_id uuid,
    p_query_embeddings jsonb,
    p_embedding_config_version text DEFAULT 'gemini-embedding-001:d1536:l2:v1',
    p_include_archived boolean DEFAULT false,
    p_limit_per_query integer DEFAULT 15
)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_limit integer := LEAST(50, GREATEST(1, COALESCE(p_limit_per_query, 15)));
    v_q jsonb;
    v_q_idx integer;
    v_vec_text text;
    v_results jsonb := '[]'::jsonb;
    v_hits jsonb;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Cross-tenant catalogue vector search denied.' USING ERRCODE = '42501';
    END IF;

    IF p_query_embeddings IS NULL OR pg_catalog.jsonb_typeof(p_query_embeddings) <> 'array' THEN
        RAISE EXCEPTION 'p_query_embeddings must be a JSON array.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.jsonb_array_length(p_query_embeddings) > 50 THEN
        RAISE EXCEPTION 'Batch semantic query limit is 50 items per request.' USING ERRCODE = '22023';
    END IF;

    FOR v_q IN SELECT * FROM pg_catalog.jsonb_array_elements(p_query_embeddings)
    LOOP
        v_q_idx := (v_q ->> 'query_index')::integer;
        IF v_q_idx IS NULL OR v_q_idx < 0 THEN
            RAISE EXCEPTION 'Valid non-negative query_index is required.' USING ERRCODE = '22023';
        END IF;
        v_vec_text := NULLIF(pg_catalog.btrim(COALESCE(v_q ->> 'embedding_text', '')), '');
        IF v_vec_text IS NULL THEN
            RAISE EXCEPTION 'Query embedding_text is required.' USING ERRCODE = '22023';
        END IF;
        IF ((v_vec_text::extensions.vector(1536)) OPERATOR(extensions.<=>) (v_vec_text::extensions.vector(1536))) IS DISTINCT FROM 0.0::double precision THEN
            RAISE EXCEPTION 'Query embedding_text must be a finite non-zero 1536-dim vector.' USING ERRCODE = '22023';
        END IF;

        SELECT COALESCE(
            pg_catalog.jsonb_agg(
                pg_catalog.jsonb_build_object(
                    'query_index', v_q_idx,
                    'item_type', ranked.item_type,
                    'item_id', ranked.item_id,
                    'vec_similarity', ranked.vec_similarity
                )
                ORDER BY ranked.vec_similarity DESC, ranked.item_type, ranked.item_id
            ),
            '[]'::jsonb
        )
        INTO v_hits
        FROM (
            SELECT
                sub.item_type,
                sub.item_id,
                (1.0 - sub.dist)::double precision AS vec_similarity
            FROM (
                SELECT
                    e.item_type,
                    e.item_id,
                    (e.embedding OPERATOR(extensions.<=>) (v_vec_text::extensions.vector(1536))) AS dist
                FROM public.catalogue_item_embeddings e
                WHERE e.company_id = p_company_id
                  AND e.embedding_config_version = p_embedding_config_version
                  AND (
                      (
                          e.item_type = 'material'
                          AND EXISTS (
                              SELECT 1
                              FROM public.materials m
                              WHERE m.company_id = e.company_id
                                AND m.id = e.item_id
                                AND (p_include_archived OR m.is_active = true)
                          )
                      )
                      OR (
                          e.item_type = 'service'
                          AND EXISTS (
                              SELECT 1
                              FROM public.services s
                              WHERE s.company_id = e.company_id
                                AND s.id = e.item_id
                                AND (p_include_archived OR s.is_active = true)
                          )
                      )
                  )
                ORDER BY e.embedding OPERATOR(extensions.<=>) (v_vec_text::extensions.vector(1536)) ASC
                LIMIT v_limit
            ) sub
        ) ranked;

        v_results := v_results || v_hits;
    END LOOP;

    RETURN v_results;
END;
$$;

REVOKE ALL ON FUNCTION public.upsert_catalogue_item_embeddings(uuid, jsonb) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.search_catalogue_item_embeddings(uuid, jsonb, text, boolean, integer) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION private._trg_invalidate_material_embeddings() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION private._trg_invalidate_service_embeddings() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION private._trg_invalidate_material_category_embeddings() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION private._trg_invalidate_service_category_embeddings() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION private._trg_invalidate_unit_embeddings() FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.upsert_catalogue_item_embeddings(uuid, jsonb) TO authenticated;
GRANT EXECUTE ON FUNCTION public.search_catalogue_item_embeddings(uuid, jsonb, text, boolean, integer) TO authenticated;

COMMIT;
