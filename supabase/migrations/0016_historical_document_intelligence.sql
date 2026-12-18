-- WireQuote Phase 4, Milestone 4.2 — Migration 0016:
-- Historical Document Intelligence: Private Document Storage, Extraction Metadata,
-- Durable Worker Processing Queue (FOR UPDATE SKIP LOCKED), Isolated Worker HMAC Secrets,
-- Structure-Aware Chunks, pgvector (1536-dim L2-Normalized HNSW) Embeddings,
-- Hybrid Search (FTS + Exact Spec + Vector RRF), and Review/Approval Audit Workflows.
-- Apply order: after 0015_ai_infrastructure.sql.
-- Manual Post-Migration Requirements:
--   1. Configure an active 32+ char worker signing secret in private.worker_attestation_secrets
--      matching HISTORICAL_WORKER_SECRET / HISTORICAL_WORKER_KEY_ID in backend/.env.
--      Do NOT reuse QUOTATION_ATTESTATION_SECRET or AI_USAGE_ATTESTATION_SECRET.
--   2. Configure dedicated low-privilege authenticated worker credentials
--      (WORKER_SUPABASE_EMAIL / WORKER_SUPABASE_PASSWORD) with ZERO company memberships.

BEGIN;

-- =============================================================================
-- 1. Enable pgvector in extensions schema & create isolated Worker Secret Store
-- =============================================================================
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE IF NOT EXISTS private.worker_attestation_secrets (
    secret_version text PRIMARY KEY CHECK (char_length(btrim(secret_version)) BETWEEN 1 AND 32),
    secret_value text NOT NULL CHECK (char_length(secret_value) >= 32),
    is_active boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    rotated_at timestamptz
);

ALTER TABLE private.worker_attestation_secrets ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE private.worker_attestation_secrets FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION private._verify_worker_attestation_hmac(
    p_key_id text,
    p_message text,
    p_provided_hmac text,
    p_expected_prefix text
)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_secret text;
    v_expected text;
BEGIN
    IF p_key_id IS NULL OR pg_catalog.btrim(p_key_id) = ''
       OR p_message IS NULL OR p_provided_hmac IS NULL
       OR p_expected_prefix IS NULL
       OR pg_catalog.strpos(p_message, p_expected_prefix || E'\n') <> 1 THEN
        RETURN false;
    END IF;

    SELECT s.secret_value
    INTO v_secret
    FROM private.worker_attestation_secrets s
    WHERE s.secret_version = pg_catalog.btrim(p_key_id)
      AND s.is_active = true
    LIMIT 1;

    IF v_secret IS NULL THEN
        RETURN false;
    END IF;

    v_expected := pg_catalog.encode(
        extensions.hmac(
            pg_catalog.convert_to(p_message, 'UTF8'),
            pg_catalog.convert_to(v_secret, 'UTF8'),
            'sha256'
        ),
        'hex'
    );

    RETURN private._constant_time_hex_equals(v_expected, p_provided_hmac);
END;
$$;

REVOKE ALL ON FUNCTION private._verify_worker_attestation_hmac(text, text, text, text) FROM PUBLIC, anon, authenticated;

-- =============================================================================
-- 2. Historical Documents, Extractions, Items, Jobs, Chunks, and Embeddings Tables
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.historical_documents (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    title text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(title)) BETWEEN 1 AND 240),
    original_filename text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(original_filename)) BETWEEN 1 AND 255),
    safe_filename text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(safe_filename)) BETWEEN 1 AND 180),
    file_extension text NOT NULL CHECK (file_extension IN ('pdf', 'docx')),
    mime_type text NOT NULL CHECK (
        mime_type IN (
            'application/pdf',
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )
    ),
    file_size_bytes bigint NOT NULL CHECK (file_size_bytes BETWEEN 1 AND 26214400),
    sha256_hash text NOT NULL CHECK (sha256_hash ~ '^[0-9a-f]{64}$'),
    storage_path text NOT NULL UNIQUE CHECK (
        storage_path ~ '^[0-9a-f-]{36}/historical/[0-9a-f-]{36}/original\.(pdf|docx)$'
    ),
    document_date date,
    source_reference text CHECK (source_reference IS NULL OR pg_catalog.char_length(source_reference) <= 120),
    customer_redacted_summary text CHECK (customer_redacted_summary IS NULL OR pg_catalog.char_length(customer_redacted_summary) <= 240),
    external_ai_authorized boolean NOT NULL DEFAULT false,
    processing_status text NOT NULL DEFAULT 'queued'
        CHECK (processing_status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')),
    extraction_status text NOT NULL DEFAULT 'pending'
        CHECK (extraction_status IN ('pending', 'processing', 'completed', 'failed', 'cancelled')),
    review_status text NOT NULL DEFAULT 'unreviewed'
        CHECK (review_status IN ('unreviewed', 'needs_correction', 'approved', 'rejected')),
    indexing_status text NOT NULL DEFAULT 'pending'
        CHECK (indexing_status IN ('pending', 'processing', 'completed', 'failed', 'skipped')),
    page_count integer CHECK (page_count IS NULL OR page_count >= 1),
    ocr_used boolean NOT NULL DEFAULT false,
    ocr_status text NOT NULL DEFAULT 'not_needed'
        CHECK (ocr_status IN ('not_needed', 'applied', 'unavailable', 'disabled', 'failed')),
    extraction_confidence numeric(4, 3) CHECK (extraction_confidence IS NULL OR (extraction_confidence >= 0 AND extraction_confidence <= 1)),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    last_error_code text CHECK (last_error_code IS NULL OR pg_catalog.char_length(last_error_code) <= 80),
    last_error_message text CHECK (last_error_message IS NULL OR pg_catalog.char_length(last_error_message) <= 600),
    reviewed_by uuid REFERENCES auth.users(id),
    reviewed_at timestamptz,
    review_notes text CHECK (review_notes IS NULL OR pg_catalog.char_length(review_notes) <= 2000),
    is_active boolean NOT NULL DEFAULT true,
    archived_at timestamptz,
    archived_by uuid REFERENCES auth.users(id),
    created_by uuid NOT NULL REFERENCES auth.users(id),
    updated_by uuid REFERENCES auth.users(id),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    UNIQUE (company_id, sha256_hash),
    UNIQUE (company_id, id)
);

CREATE INDEX IF NOT EXISTS idx_historical_documents_company_status
    ON public.historical_documents (company_id, is_active, processing_status, review_status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_historical_documents_company_date
    ON public.historical_documents (company_id, document_date DESC NULLS LAST, created_at DESC);

CREATE TABLE IF NOT EXISTS public.historical_quotation_extractions (
    document_id uuid PRIMARY KEY,
    company_id uuid NOT NULL,
    extraction_method text NOT NULL DEFAULT 'deterministic'
        CHECK (extraction_method IN ('deterministic', 'hybrid_ai', 'human_edited')),
    quotation_reference_raw text CHECK (quotation_reference_raw IS NULL OR pg_catalog.char_length(quotation_reference_raw) <= 160),
    quotation_date_raw text CHECK (quotation_date_raw IS NULL OR pg_catalog.char_length(quotation_date_raw) <= 80),
    quotation_date_normalized date,
    currency_raw text CHECK (currency_raw IS NULL OR pg_catalog.char_length(currency_raw) <= 24),
    currency_normalized text CHECK (currency_normalized IS NULL OR pg_catalog.char_length(currency_normalized) <= 12),
    project_description text CHECK (project_description IS NULL OR pg_catalog.char_length(project_description) <= 2000),
    customer_summary_redacted text CHECK (customer_summary_redacted IS NULL OR pg_catalog.char_length(customer_summary_redacted) <= 400),
    quoted_total_raw text CHECK (quoted_total_raw IS NULL OR pg_catalog.char_length(quoted_total_raw) <= 80),
    quoted_total_normalized numeric(14, 2) CHECK (quoted_total_normalized IS NULL OR quoted_total_normalized >= 0),
    tax_info_raw text CHECK (tax_info_raw IS NULL OR pg_catalog.char_length(tax_info_raw) <= 240),
    tax_rate_normalized numeric(5, 2) CHECK (tax_rate_normalized IS NULL OR (tax_rate_normalized >= 0 AND tax_rate_normalized <= 100)),
    discounts_raw text CHECK (discounts_raw IS NULL OR pg_catalog.char_length(discounts_raw) <= 240),
    requested_advance_raw text CHECK (requested_advance_raw IS NULL OR pg_catalog.char_length(requested_advance_raw) <= 160),
    requested_advance_normalized numeric(14, 2) CHECK (requested_advance_normalized IS NULL OR requested_advance_normalized >= 0),
    payment_terms text CHECK (payment_terms IS NULL OR pg_catalog.char_length(payment_terms) <= 2000),
    commercial_terms jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_locators jsonb NOT NULL DEFAULT '{}'::jsonb,
    extraction_warnings jsonb NOT NULL DEFAULT '[]'::jsonb,
    raw_extracted_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    financial_inconsistency_flagged boolean NOT NULL DEFAULT false,
    financial_inconsistency_details text CHECK (financial_inconsistency_details IS NULL OR pg_catalog.char_length(financial_inconsistency_details) <= 1000),
    extracted_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_by uuid REFERENCES auth.users(id),
    CONSTRAINT fk_hist_extract_doc_company
        FOREIGN KEY (company_id, document_id)
        REFERENCES public.historical_documents(company_id, id)
        ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS public.historical_quotation_items (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL,
    document_id uuid NOT NULL,
    line_index integer NOT NULL CHECK (line_index >= 0),
    item_category text NOT NULL DEFAULT 'material'
        CHECK (item_category IN ('material', 'labour_service', 'other')),
    description text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(description)) BETWEEN 1 AND 2000),
    brand text CHECK (brand IS NULL OR pg_catalog.char_length(brand) <= 120),
    model_number text CHECK (model_number IS NULL OR pg_catalog.char_length(model_number) <= 120),
    technical_specs text CHECK (technical_specs IS NULL OR pg_catalog.char_length(technical_specs) <= 1000),
    normalized_spec_tokens text[] NOT NULL DEFAULT '{}'::text[],
    electrical_ratings jsonb NOT NULL DEFAULT '{}'::jsonb,
    quantity_raw text CHECK (quantity_raw IS NULL OR pg_catalog.char_length(quantity_raw) <= 64),
    quantity_normalized numeric(14, 4) CHECK (quantity_normalized IS NULL OR quantity_normalized >= 0),
    unit_raw text CHECK (unit_raw IS NULL OR pg_catalog.char_length(unit_raw) <= 64),
    unit_normalized text CHECK (unit_normalized IS NULL OR pg_catalog.char_length(unit_normalized) <= 64),
    unit_rate_raw text CHECK (unit_rate_raw IS NULL OR pg_catalog.char_length(unit_rate_raw) <= 64),
    unit_rate_normalized numeric(14, 2) CHECK (unit_rate_normalized IS NULL OR unit_rate_normalized >= 0),
    line_amount_raw text CHECK (line_amount_raw IS NULL OR pg_catalog.char_length(line_amount_raw) <= 64),
    line_amount_normalized numeric(14, 2) CHECK (line_amount_normalized IS NULL OR line_amount_normalized >= 0),
    currency_code text NOT NULL DEFAULT 'INR' CHECK (pg_catalog.char_length(pg_catalog.btrim(currency_code)) BETWEEN 3 AND 10),
    tax_rate_raw text CHECK (tax_rate_raw IS NULL OR pg_catalog.char_length(tax_rate_raw) <= 48),
    page_number integer CHECK (page_number IS NULL OR page_number >= 1),
    table_index integer CHECK (table_index IS NULL OR table_index >= 0),
    row_index integer CHECK (row_index IS NULL OR row_index >= 0),
    source_locator text CHECK (source_locator IS NULL OR pg_catalog.char_length(source_locator) <= 180),
    confidence numeric(4, 3) CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
    provenance text NOT NULL DEFAULT 'deterministic'
        CHECK (provenance IN ('deterministic', 'ai_extracted', 'human_corrected')),
    original_ai_snapshot jsonb,
    needs_review boolean NOT NULL DEFAULT false,
    missing_value_flags jsonb NOT NULL DEFAULT '[]'::jsonb,
    is_edited boolean NOT NULL DEFAULT false,
    edited_by uuid REFERENCES auth.users(id),
    edited_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT fk_hist_item_doc_company
        FOREIGN KEY (company_id, document_id)
        REFERENCES public.historical_documents(company_id, id)
        ON DELETE CASCADE,
    UNIQUE (company_id, id)
);

CREATE INDEX IF NOT EXISTS idx_historical_items_doc_line
    ON public.historical_quotation_items (company_id, document_id, line_index);

CREATE TABLE IF NOT EXISTS public.historical_processing_jobs (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL,
    document_id uuid NOT NULL,
    stage text NOT NULL DEFAULT 'full_pipeline'
        CHECK (stage IN ('full_pipeline', 'extraction_only', 'indexing_only')),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'processing', 'completed', 'failed', 'cancelled')),
    requested_by uuid NOT NULL REFERENCES auth.users(id),
    external_ai_authorized boolean NOT NULL DEFAULT false,
    priority integer NOT NULL DEFAULT 100 CHECK (priority BETWEEN 1 AND 1000),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 5),
    progress_pct integer NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
    progress_message text CHECK (progress_message IS NULL OR pg_catalog.char_length(progress_message) <= 300),
    worker_id text CHECK (worker_id IS NULL OR pg_catalog.char_length(worker_id) <= 120),
    claimed_by_user_id uuid REFERENCES auth.users(id),
    claimed_at timestamptz,
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    next_retry_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    last_error_code text CHECK (last_error_code IS NULL OR pg_catalog.char_length(last_error_code) <= 80),
    last_error_message text CHECK (last_error_message IS NULL OR pg_catalog.char_length(last_error_message) <= 600),
    started_at timestamptz,
    completed_at timestamptz,
    cancelled_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT fk_hist_job_doc_company
        FOREIGN KEY (company_id, document_id)
        REFERENCES public.historical_documents(company_id, id)
        ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_historical_active_job_per_doc
    ON public.historical_processing_jobs (company_id, document_id)
    WHERE status IN ('queued', 'processing');

CREATE INDEX IF NOT EXISTS idx_historical_jobs_claim_queue
    ON public.historical_processing_jobs (status, next_retry_at, priority, created_at)
    WHERE status = 'queued';

CREATE INDEX IF NOT EXISTS idx_historical_jobs_active_leases
    ON public.historical_processing_jobs (company_id, status, lease_expires_at)
    WHERE status = 'processing';

CREATE TABLE IF NOT EXISTS public.historical_document_chunks (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL,
    document_id uuid NOT NULL,
    item_id uuid,
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    chunk_type text NOT NULL CHECK (
        chunk_type IN (
            'quotation_overview',
            'material_item',
            'labour_service_item',
            'item_group',
            'commercial_terms',
            'technical_specifications'
        )
    ),
    source_locator text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(source_locator)) BETWEEN 1 AND 180),
    page_number integer CHECK (page_number IS NULL OR page_number >= 1),
    section_title text CHECK (section_title IS NULL OR pg_catalog.char_length(section_title) <= 200),
    normalized_content text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(normalized_content)) BETWEEN 1 AND 8000),
    exact_codes text[] NOT NULL DEFAULT '{}'::text[],
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    document_date date,
    currency_code text NOT NULL DEFAULT 'INR',
    review_status text NOT NULL DEFAULT 'unreviewed'
        CHECK (review_status IN ('unreviewed', 'needs_correction', 'approved', 'rejected')),
    fts_tsv tsvector GENERATED ALWAYS AS (
        pg_catalog.to_tsvector(
            'english',
            COALESCE(normalized_content, '')
            || ' '
            || COALESCE(section_title, '')
            || ' '
            || COALESCE(source_locator, '')
        )
    ) STORED,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT fk_hist_chunk_doc_company
        FOREIGN KEY (company_id, document_id)
        REFERENCES public.historical_documents(company_id, id)
        ON DELETE CASCADE,
    CONSTRAINT fk_hist_chunk_item_company
        FOREIGN KEY (company_id, item_id)
        REFERENCES public.historical_quotation_items(company_id, id)
        ON DELETE SET NULL,
    UNIQUE (company_id, document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_historical_chunks_fts_tsv
    ON public.historical_document_chunks USING gin (fts_tsv);

CREATE INDEX IF NOT EXISTS idx_historical_chunks_exact_codes
    ON public.historical_document_chunks USING gin (exact_codes);

CREATE INDEX IF NOT EXISTS idx_historical_chunks_company_filters
    ON public.historical_document_chunks (company_id, review_status, chunk_type, document_date DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS public.historical_chunk_embeddings (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    document_id uuid NOT NULL,
    chunk_id uuid NOT NULL REFERENCES public.historical_document_chunks(id) ON DELETE CASCADE,
    embedding_model text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(embedding_model)) BETWEEN 2 AND 120),
    embedding_dimensions integer NOT NULL CHECK (embedding_dimensions = 1536),
    embedding_config_version text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(embedding_config_version)) BETWEEN 2 AND 80),
    task_type text NOT NULL CHECK (pg_catalog.char_length(pg_catalog.btrim(task_type)) BETWEEN 2 AND 64),
    is_normalized boolean NOT NULL DEFAULT true,
    embedding extensions.vector(1536) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT fk_hist_emb_doc_company
        FOREIGN KEY (company_id, document_id)
        REFERENCES public.historical_documents(company_id, id)
        ON DELETE CASCADE,
    UNIQUE (chunk_id, embedding_config_version)
);

CREATE INDEX IF NOT EXISTS idx_historical_chunk_embeddings_company_version
    ON public.historical_chunk_embeddings (company_id, embedding_config_version);

CREATE INDEX IF NOT EXISTS idx_historical_chunk_embeddings_hnsw
    ON public.historical_chunk_embeddings USING hnsw (embedding extensions.vector_cosine_ops);

-- =============================================================================
-- 3. Strict RLS & Privileges (Zero direct client writes; member-scoped SELECT only)
-- =============================================================================
ALTER TABLE public.historical_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historical_quotation_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historical_quotation_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historical_processing_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historical_document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.historical_chunk_embeddings ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.historical_documents FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.historical_quotation_extractions FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.historical_quotation_items FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.historical_processing_jobs FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.historical_document_chunks FROM PUBLIC, anon, authenticated;
REVOKE ALL ON TABLE public.historical_chunk_embeddings FROM PUBLIC, anon, authenticated;

GRANT SELECT ON TABLE public.historical_documents TO authenticated;
GRANT SELECT ON TABLE public.historical_quotation_extractions TO authenticated;
GRANT SELECT ON TABLE public.historical_quotation_items TO authenticated;
GRANT SELECT ON TABLE public.historical_processing_jobs TO authenticated;
GRANT SELECT ON TABLE public.historical_document_chunks TO authenticated;
GRANT SELECT ON TABLE public.historical_chunk_embeddings TO authenticated;

CREATE POLICY historical_documents_select_member
    ON public.historical_documents FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

CREATE POLICY historical_extractions_select_member
    ON public.historical_quotation_extractions FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

CREATE POLICY historical_items_select_member
    ON public.historical_quotation_items FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

CREATE POLICY historical_jobs_select_member
    ON public.historical_processing_jobs FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

CREATE POLICY historical_chunks_select_member
    ON public.historical_document_chunks FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

CREATE POLICY historical_embeddings_select_member
    ON public.historical_chunk_embeddings FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

-- =============================================================================
-- 4. Private Storage Bucket ('historical-documents') & Scoped RLS Policies
-- =============================================================================
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'historical-documents',
    'historical-documents',
    false,
    26214400,
    ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    ]::text[]
)
ON CONFLICT (id) DO UPDATE SET
    public = EXCLUDED.public,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

CREATE OR REPLACE FUNCTION public._is_valid_historical_object_path(p_object_name text)
RETURNS boolean
LANGUAGE sql
IMMUTABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT p_object_name IS NOT NULL
       AND pg_catalog.array_length(pg_catalog.string_to_array(p_object_name, '/'), 1) = 4
       AND (pg_catalog.string_to_array(p_object_name, '/'))[1] ~ '^[0-9a-f-]{36}$'
       AND (pg_catalog.string_to_array(p_object_name, '/'))[2] = 'historical'
       AND (pg_catalog.string_to_array(p_object_name, '/'))[3] ~ '^[0-9a-f-]{36}$'
       AND (pg_catalog.string_to_array(p_object_name, '/'))[4] IN ('original.pdf', 'original.docx');
$$;

CREATE OR REPLACE FUNCTION public._can_worker_read_historical_document(p_object_name text)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT auth.uid() IS NOT NULL
       AND public._is_valid_historical_object_path(p_object_name)
       AND EXISTS (
           SELECT 1
           FROM public.historical_documents d
           JOIN public.historical_processing_jobs j
             ON j.company_id = d.company_id
            AND j.document_id = d.id
           WHERE d.storage_path = p_object_name
             AND j.status = 'processing'
             AND j.claimed_by_user_id = auth.uid()
             AND j.lease_expires_at > pg_catalog.now()
       );
$$;

REVOKE ALL ON FUNCTION public._is_valid_historical_object_path(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public._is_valid_historical_object_path(text) TO authenticated;
REVOKE ALL ON FUNCTION public._can_worker_read_historical_document(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public._can_worker_read_historical_document(text) TO authenticated;

CREATE POLICY historical_storage_select_member_or_active_worker
    ON storage.objects FOR SELECT TO authenticated
    USING (
        bucket_id = 'historical-documents'
        AND public._is_valid_historical_object_path(name)
        AND (
            public.is_company_member(((pg_catalog.string_to_array(name, '/'))[1])::uuid)
            OR public._can_worker_read_historical_document(name)
        )
    );

CREATE POLICY historical_storage_insert_admin
    ON storage.objects FOR INSERT TO authenticated
    WITH CHECK (
        bucket_id = 'historical-documents'
        AND public._is_valid_historical_object_path(name)
        AND public.is_company_admin(((pg_catalog.string_to_array(name, '/'))[1])::uuid)
    );

CREATE POLICY historical_storage_delete_admin
    ON storage.objects FOR DELETE TO authenticated
    USING (
        bucket_id = 'historical-documents'
        AND public._is_valid_historical_object_path(name)
        AND public.is_company_admin(((pg_catalog.string_to_array(name, '/'))[1])::uuid)
    );

-- =============================================================================
-- 5. User-Facing Lifecycle, Review, Approval, Archive & Deletion RPCs
-- =============================================================================
CREATE OR REPLACE FUNCTION public.create_historical_document_with_job(
    p_company_id uuid,
    p_document_id uuid,
    p_title text,
    p_original_filename text,
    p_safe_filename text,
    p_file_extension text,
    p_mime_type text,
    p_file_size_bytes bigint,
    p_sha256_hash text,
    p_storage_path text,
    p_document_date date DEFAULT NULL,
    p_source_reference text DEFAULT NULL,
    p_external_ai_authorized boolean DEFAULT false
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_existing_id uuid;
    v_pending_count integer;
    v_doc public.historical_documents;
    v_job public.historical_processing_jobs;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may upload historical documents.'
            USING ERRCODE = '42501';
    END IF;

    -- Prevent race on duplicate SHA-256 or per-company pending flood
    PERFORM 1 FROM public.companies c WHERE c.id = p_company_id FOR KEY SHARE;

    SELECT d.id
    INTO v_existing_id
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id
      AND d.sha256_hash = pg_catalog.lower(pg_catalog.btrim(p_sha256_hash))
    LIMIT 1;

    IF v_existing_id IS NOT NULL THEN
        RAISE EXCEPTION 'A historical document with identical SHA-256 content already exists in this company workspace.'
            USING ERRCODE = '23505';
    END IF;

    SELECT COUNT(*)
    INTO v_pending_count
    FROM public.historical_processing_jobs j
    WHERE j.company_id = p_company_id
      AND j.status IN ('queued', 'processing');

    IF v_pending_count >= 50 THEN
        RAISE EXCEPTION 'Company historical processing queue limit (50 active/queued jobs) reached.'
            USING ERRCODE = '42901';
    END IF;

    INSERT INTO public.historical_documents (
        id,
        company_id,
        title,
        original_filename,
        safe_filename,
        file_extension,
        mime_type,
        file_size_bytes,
        sha256_hash,
        storage_path,
        document_date,
        source_reference,
        external_ai_authorized,
        processing_status,
        extraction_status,
        review_status,
        indexing_status,
        created_by,
        updated_by,
        created_at,
        updated_at
    )
    VALUES (
        p_document_id,
        p_company_id,
        pg_catalog.btrim(p_title),
        pg_catalog.btrim(p_original_filename),
        pg_catalog.btrim(p_safe_filename),
        pg_catalog.lower(pg_catalog.btrim(p_file_extension)),
        pg_catalog.lower(pg_catalog.btrim(p_mime_type)),
        p_file_size_bytes,
        pg_catalog.lower(pg_catalog.btrim(p_sha256_hash)),
        pg_catalog.btrim(p_storage_path),
        p_document_date,
        NULLIF(pg_catalog.btrim(COALESCE(p_source_reference, '')), ''),
        COALESCE(p_external_ai_authorized, false),
        'queued',
        'pending',
        'unreviewed',
        'pending',
        v_user_id,
        v_user_id,
        v_now,
        v_now
    )
    RETURNING * INTO v_doc;

    INSERT INTO public.historical_processing_jobs (
        company_id,
        document_id,
        stage,
        status,
        requested_by,
        external_ai_authorized,
        progress_pct,
        progress_message
    )
    VALUES (
        p_company_id,
        v_doc.id,
        'full_pipeline',
        'queued',
        v_user_id,
        COALESCE(p_external_ai_authorized, false),
        0,
        'Queued for extraction and indexing'
    )
    RETURNING * INTO v_job;

    RETURN pg_catalog.jsonb_build_object(
        'document', pg_catalog.to_jsonb(v_doc),
        'job', pg_catalog.to_jsonb(v_job)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.create_historical_document_with_job(uuid, uuid, text, text, text, text, text, bigint, text, text, date, text, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_historical_document_with_job(uuid, uuid, text, text, text, text, text, bigint, text, text, date, text, boolean) TO authenticated;

CREATE OR REPLACE FUNCTION public.retry_historical_document_job(
    p_company_id uuid,
    p_document_id uuid,
    p_stage text DEFAULT 'full_pipeline',
    p_external_ai_authorized boolean DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_doc public.historical_documents;
    v_job public.historical_processing_jobs;
    v_next_ai boolean;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may retry or reprocess historical documents.'
            USING ERRCODE = '42501';
    END IF;

    IF p_stage NOT IN ('full_pipeline', 'extraction_only', 'indexing_only') THEN
        RAISE EXCEPTION 'Invalid processing stage.' USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF NOT v_doc.is_active THEN
        RAISE EXCEPTION 'Archived historical documents must be restored before reprocessing.'
            USING ERRCODE = '42501';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.historical_processing_jobs j
        WHERE j.company_id = p_company_id
          AND j.document_id = p_document_id
          AND j.status IN ('queued', 'processing')
    ) THEN
        RAISE EXCEPTION 'An active or queued processing job already exists for this document.'
            USING ERRCODE = '23505';
    END IF;

    v_next_ai := COALESCE(p_external_ai_authorized, v_doc.external_ai_authorized);

    UPDATE public.historical_documents d
    SET
        external_ai_authorized = v_next_ai,
        processing_status = 'queued',
        extraction_status = CASE WHEN p_stage = 'indexing_only' THEN d.extraction_status ELSE 'pending' END,
        indexing_status = 'pending',
        last_error_code = NULL,
        last_error_message = NULL,
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    INSERT INTO public.historical_processing_jobs (
        company_id,
        document_id,
        stage,
        status,
        requested_by,
        external_ai_authorized,
        progress_pct,
        progress_message
    )
    VALUES (
        p_company_id,
        p_document_id,
        p_stage,
        'queued',
        v_user_id,
        v_next_ai,
        0,
        'Queued for reprocessing'
    )
    RETURNING * INTO v_job;

    RETURN pg_catalog.jsonb_build_object(
        'document', pg_catalog.to_jsonb(v_doc),
        'job', pg_catalog.to_jsonb(v_job)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.retry_historical_document_job(uuid, uuid, text, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.retry_historical_document_job(uuid, uuid, text, boolean) TO authenticated;

CREATE OR REPLACE FUNCTION public.cancel_historical_document_job(
    p_company_id uuid,
    p_document_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_job public.historical_processing_jobs;
    v_doc public.historical_documents;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may cancel historical processing jobs.'
            USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.company_id = p_company_id
      AND j.document_id = p_document_id
      AND j.status IN ('queued', 'processing')
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'No queued or active processing job found for this document.' USING ERRCODE = 'P0002';
    END IF;

    UPDATE public.historical_processing_jobs j
    SET
        status = 'cancelled',
        cancelled_at = v_now,
        lease_expires_at = NULL,
        progress_message = 'Cancelled by administrator',
        updated_at = v_now
    WHERE j.id = v_job.id
    RETURNING * INTO v_job;

    UPDATE public.historical_documents d
    SET
        processing_status = 'cancelled',
        extraction_status = CASE WHEN d.extraction_status IN ('pending', 'processing') THEN 'cancelled' ELSE d.extraction_status END,
        indexing_status = CASE WHEN d.indexing_status IN ('pending', 'processing') THEN 'skipped' ELSE d.indexing_status END,
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    RETURN pg_catalog.jsonb_build_object(
        'document', pg_catalog.to_jsonb(v_doc),
        'job', pg_catalog.to_jsonb(v_job)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.cancel_historical_document_job(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.cancel_historical_document_job(uuid, uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.save_historical_extraction_review(
    p_company_id uuid,
    p_document_id uuid,
    p_expected_version integer,
    p_metadata jsonb,
    p_items jsonb,
    p_review_notes text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_doc public.historical_documents;
    v_item jsonb;
    v_idx integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    -- Owners, admins, and estimators may review/correct extracted metadata & items
    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to edit historical extraction review.'
            USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version <> v_doc.version THEN
        RAISE EXCEPTION 'Historical document version mismatch; reload before saving review.'
            USING ERRCODE = '40001';
    END IF;

    IF v_doc.extraction_status <> 'completed' THEN
        RAISE EXCEPTION 'Document extraction must complete before review edits can be saved.'
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.historical_quotation_extractions e
    SET
        extraction_method = 'human_edited',
        quotation_reference_raw = COALESCE(p_metadata->>'quotation_reference_raw', e.quotation_reference_raw),
        quotation_date_normalized = COALESCE((p_metadata->>'quotation_date_normalized')::date, e.quotation_date_normalized),
        currency_normalized = COALESCE(NULLIF(pg_catalog.btrim(p_metadata->>'currency_normalized'), ''), e.currency_normalized),
        project_description = COALESCE(p_metadata->>'project_description', e.project_description),
        quoted_total_normalized = CASE
            WHEN p_metadata ? 'quoted_total_normalized' AND p_metadata->>'quoted_total_normalized' IS NOT NULL
                THEN (p_metadata->>'quoted_total_normalized')::numeric(14, 2)
            ELSE e.quoted_total_normalized
        END,
        tax_rate_normalized = CASE
            WHEN p_metadata ? 'tax_rate_normalized' AND p_metadata->>'tax_rate_normalized' IS NOT NULL
                THEN (p_metadata->>'tax_rate_normalized')::numeric(5, 2)
            ELSE e.tax_rate_normalized
        END,
        payment_terms = COALESCE(p_metadata->>'payment_terms', e.payment_terms),
        extraction_warnings = COALESCE(p_metadata->'extraction_warnings', e.extraction_warnings),
        updated_by = v_user_id,
        updated_at = v_now
    WHERE e.company_id = p_company_id AND e.document_id = p_document_id;

    DELETE FROM public.historical_quotation_items i
    WHERE i.company_id = p_company_id AND i.document_id = p_document_id;

    FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(COALESCE(p_items, '[]'::jsonb)) LOOP
        INSERT INTO public.historical_quotation_items (
            id,
            company_id,
            document_id,
            line_index,
            item_category,
            description,
            brand,
            model_number,
            technical_specs,
            normalized_spec_tokens,
            electrical_ratings,
            quantity_raw,
            quantity_normalized,
            unit_raw,
            unit_normalized,
            unit_rate_raw,
            unit_rate_normalized,
            line_amount_raw,
            line_amount_normalized,
            currency_code,
            tax_rate_raw,
            page_number,
            table_index,
            row_index,
            source_locator,
            confidence,
            provenance,
            original_ai_snapshot,
            needs_review,
            missing_value_flags,
            is_edited,
            edited_by,
            edited_at
        )
        VALUES (
            COALESCE((NULLIF(v_item->>'id', ''))::uuid, pg_catalog.gen_random_uuid()),
            p_company_id,
            p_document_id,
            v_idx,
            COALESCE(NULLIF(v_item->>'item_category', ''), 'material'),
            pg_catalog.btrim(v_item->>'description'),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'brand', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'model_number', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'technical_specs', '')), ''),
            COALESCE(
                ARRAY(SELECT pg_catalog.jsonb_array_elements_text(v_item->'normalized_spec_tokens')),
                '{}'::text[]
            ),
            COALESCE(v_item->'electrical_ratings', '{}'::jsonb),
            NULLIF(v_item->>'quantity_raw', ''),
            (NULLIF(v_item->>'quantity_normalized', ''))::numeric(14, 4),
            NULLIF(v_item->>'unit_raw', ''),
            NULLIF(v_item->>'unit_normalized', ''),
            NULLIF(v_item->>'unit_rate_raw', ''),
            (NULLIF(v_item->>'unit_rate_normalized', ''))::numeric(14, 2),
            NULLIF(v_item->>'line_amount_raw', ''),
            (NULLIF(v_item->>'line_amount_normalized', ''))::numeric(14, 2),
            COALESCE(NULLIF(v_item->>'currency_code', ''), 'INR'),
            NULLIF(v_item->>'tax_rate_raw', ''),
            (NULLIF(v_item->>'page_number', ''))::integer,
            (NULLIF(v_item->>'table_index', ''))::integer,
            (NULLIF(v_item->>'row_index', ''))::integer,
            NULLIF(v_item->>'source_locator', ''),
            (NULLIF(v_item->>'confidence', ''))::numeric(4, 3),
            CASE
                WHEN COALESCE((v_item->>'is_edited')::boolean, false) THEN 'human_corrected'
                ELSE COALESCE(NULLIF(v_item->>'provenance', ''), 'human_corrected')
            END,
            v_item->'original_ai_snapshot',
            COALESCE((v_item->>'needs_review')::boolean, false),
            COALESCE(v_item->'missing_value_flags', '[]'::jsonb),
            COALESCE((v_item->>'is_edited')::boolean, true),
            v_user_id,
            v_now
        );
        v_idx := v_idx + 1;
    END LOOP;

    UPDATE public.historical_documents d
    SET
        document_date = COALESCE((p_metadata->>'quotation_date_normalized')::date, d.document_date),
        review_status = 'needs_correction',
        review_notes = COALESCE(p_review_notes, d.review_notes),
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    UPDATE public.historical_document_chunks c
    SET
        review_status = v_doc.review_status,
        document_date = v_doc.document_date,
        updated_at = v_now
    WHERE c.company_id = p_company_id AND c.document_id = p_document_id;

    RETURN pg_catalog.to_jsonb(v_doc);
END;
$$;

REVOKE ALL ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.approve_or_reject_historical_extraction(
    p_company_id uuid,
    p_document_id uuid,
    p_decision text,
    p_expected_version integer,
    p_review_notes text DEFAULT NULL
)
RETURNS public.historical_documents
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_doc public.historical_documents;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may approve or reject historical extractions.'
            USING ERRCODE = '42501';
    END IF;

    IF p_decision NOT IN ('approved', 'rejected') THEN
        RAISE EXCEPTION 'Review decision must be approved or rejected.' USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version <> v_doc.version THEN
        RAISE EXCEPTION 'Historical document version mismatch; reload before approving.'
            USING ERRCODE = '40001';
    END IF;

    IF p_decision = 'approved' AND v_doc.extraction_status <> 'completed' THEN
        RAISE EXCEPTION 'Cannot approve extraction until extraction_status is completed.'
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.historical_documents d
    SET
        review_status = p_decision,
        reviewed_by = v_user_id,
        reviewed_at = v_now,
        review_notes = COALESCE(NULLIF(pg_catalog.btrim(COALESCE(p_review_notes, '')), ''), d.review_notes),
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    UPDATE public.historical_document_chunks c
    SET
        review_status = p_decision,
        updated_at = v_now
    WHERE c.company_id = p_company_id AND c.document_id = p_document_id;

    RETURN v_doc;
END;
$$;

REVOKE ALL ON FUNCTION public.approve_or_reject_historical_extraction(uuid, uuid, text, integer, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.approve_or_reject_historical_extraction(uuid, uuid, text, integer, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.set_historical_document_active_state(
    p_company_id uuid,
    p_document_id uuid,
    p_is_active boolean
)
RETURNS public.historical_documents
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_doc public.historical_documents;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may archive or restore historical documents.'
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.historical_documents d
    SET
        is_active = p_is_active,
        archived_at = CASE WHEN p_is_active THEN NULL ELSE v_now END,
        archived_by = CASE WHEN p_is_active THEN NULL ELSE v_user_id END,
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    RETURN v_doc;
END;
$$;

REVOKE ALL ON FUNCTION public.set_historical_document_active_state(uuid, uuid, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_historical_document_active_state(uuid, uuid, boolean) TO authenticated;

CREATE OR REPLACE FUNCTION public.delete_historical_document(
    p_company_id uuid,
    p_document_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_doc public.historical_documents;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may permanently delete historical documents.'
            USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.historical_processing_jobs j
        WHERE j.company_id = p_company_id
          AND j.document_id = p_document_id
          AND j.status = 'processing'
          AND j.lease_expires_at > pg_catalog.now()
    ) THEN
        RAISE EXCEPTION 'Cancel active worker processing before deleting this historical document.'
            USING ERRCODE = '42501';
    END IF;

    DELETE FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id;

    RETURN pg_catalog.jsonb_build_object(
        'deleted_id', v_doc.id,
        'storage_path', v_doc.storage_path
    );
END;
$$;

REVOKE ALL ON FUNCTION public.delete_historical_document(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.delete_historical_document(uuid, uuid) TO authenticated;

-- =============================================================================
-- 6. Worker Queue Claim, Heartbeat, Extraction/Indexing Persistence & Delegated AI Quotas
-- =============================================================================
CREATE OR REPLACE FUNCTION public.claim_historical_processing_job(
    p_worker_id text,
    p_lease_seconds integer DEFAULT 180,
    p_per_tenant_limit integer DEFAULT 2,
    p_expires_at_epoch bigint DEFAULT 0,
    p_key_id text DEFAULT '',
    p_attestation_hmac text DEFAULT ''
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_msg text;
    v_job public.historical_processing_jobs;
    v_doc public.historical_documents;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Worker authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_lease_seconds < 30 OR p_lease_seconds > 900 OR p_per_tenant_limit < 1 OR p_per_tenant_limit > 20 THEN
        RAISE EXCEPTION 'Invalid worker lease or concurrency parameters.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.btrim(COALESCE(p_worker_id, '')) = '' OR pg_catalog.strpos(p_worker_id, E'\n') > 0 THEN
        RAISE EXCEPTION 'Invalid worker identifier.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-claim:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.btrim(p_worker_id),
        p_lease_seconds::text,
        p_per_tenant_limit::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-claim:v1') THEN
        RAISE EXCEPTION 'Invalid worker claim attestation signature.' USING ERRCODE = '42501';
    END IF;

    -- Reap expired worker leases deterministically so crashed jobs recover cleanly
    WITH reaped AS (
        UPDATE public.historical_processing_jobs j
        SET
            status = CASE WHEN j.attempt_count < j.max_attempts THEN 'queued' ELSE 'failed' END,
            next_retry_at = CASE
                WHEN j.attempt_count < j.max_attempts
                    THEN v_now + pg_catalog.make_interval(secs => LEAST(120, 15 * GREATEST(1, j.attempt_count)))
                ELSE j.next_retry_at
            END,
            claimed_by_user_id = NULL,
            worker_id = NULL,
            lease_expires_at = NULL,
            last_error_code = 'worker_lease_expired',
            last_error_message = 'Worker lease expired before completion; recovered by queue reaper.',
            completed_at = CASE WHEN j.attempt_count < j.max_attempts THEN NULL ELSE v_now END,
            updated_at = v_now
        WHERE j.status = 'processing'
          AND j.lease_expires_at < v_now
        RETURNING j.company_id, j.document_id, j.status, j.last_error_code, j.last_error_message
    )
    UPDATE public.historical_documents d
    SET
        processing_status = r.status,
        last_error_code = r.last_error_code,
        last_error_message = r.last_error_message,
        updated_at = v_now
    FROM reaped r
    WHERE d.company_id = r.company_id AND d.id = r.document_id;

    -- Atomically claim oldest eligible queued job respecting per-tenant active cap
    SELECT j.*
    INTO v_job
    FROM public.historical_processing_jobs j
    JOIN public.historical_documents d
      ON d.company_id = j.company_id AND d.id = j.document_id
    WHERE j.status = 'queued'
      AND d.is_active = true
      AND j.next_retry_at <= v_now
      AND (
          SELECT COUNT(*)
          FROM public.historical_processing_jobs active_j
          WHERE active_j.company_id = j.company_id
            AND active_j.status = 'processing'
      ) < p_per_tenant_limit
    ORDER BY j.priority ASC, j.next_retry_at ASC, j.created_at ASC
    FOR UPDATE OF j SKIP LOCKED
    LIMIT 1;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    UPDATE public.historical_processing_jobs j
    SET
        status = 'processing',
        attempt_count = j.attempt_count + 1,
        worker_id = pg_catalog.btrim(p_worker_id),
        claimed_by_user_id = v_user_id,
        claimed_at = v_now,
        started_at = COALESCE(j.started_at, v_now),
        heartbeat_at = v_now,
        lease_expires_at = v_now + pg_catalog.make_interval(secs => p_lease_seconds),
        progress_pct = GREATEST(j.progress_pct, 5),
        progress_message = 'Claimed by background worker',
        updated_at = v_now
    WHERE j.id = v_job.id
    RETURNING * INTO v_job;

    UPDATE public.historical_documents d
    SET
        processing_status = 'processing',
        extraction_status = CASE WHEN v_job.stage = 'indexing_only' THEN d.extraction_status ELSE 'processing' END,
        indexing_status = CASE WHEN v_job.stage = 'extraction_only' THEN d.indexing_status ELSE 'processing' END,
        attempt_count = d.attempt_count + 1,
        updated_at = v_now
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id
    RETURNING * INTO v_doc;

    RETURN pg_catalog.jsonb_build_object(
        'job', pg_catalog.to_jsonb(v_job),
        'document', pg_catalog.to_jsonb(v_doc)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.claim_historical_processing_job(text, integer, integer, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_historical_processing_job(text, integer, integer, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.heartbeat_historical_processing_job(
    p_job_id uuid,
    p_worker_id text,
    p_lease_seconds integer,
    p_progress_pct integer,
    p_progress_message text,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_msg text;
    v_job public.historical_processing_jobs;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-heartbeat:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.btrim(p_worker_id),
        p_lease_seconds::text,
        p_progress_pct::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-heartbeat:v1') THEN
        RAISE EXCEPTION 'Invalid worker heartbeat attestation.' USING ERRCODE = '42501';
    END IF;

    UPDATE public.historical_processing_jobs j
    SET
        heartbeat_at = v_now,
        lease_expires_at = v_now + pg_catalog.make_interval(secs => p_lease_seconds),
        progress_pct = p_progress_pct,
        progress_message = COALESCE(NULLIF(pg_catalog.btrim(p_progress_message), ''), j.progress_message),
        updated_at = v_now
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_user_id
    RETURNING * INTO v_job;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Job lease lost or job already cancelled/settled.' USING ERRCODE = '40001';
    END IF;

    RETURN pg_catalog.to_jsonb(v_job);
END;
$$;

REVOKE ALL ON FUNCTION public.heartbeat_historical_processing_job(uuid, text, integer, integer, text, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.heartbeat_historical_processing_job(uuid, text, integer, integer, text, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.persist_historical_extraction_result(
    p_job_id uuid,
    p_worker_id text,
    p_page_count integer,
    p_ocr_used boolean,
    p_ocr_status text,
    p_extraction_confidence numeric,
    p_extraction jsonb,
    p_items jsonb,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_msg text;
    v_job public.historical_processing_jobs;
    v_item jsonb;
    v_idx integer := 0;
    v_inserted_items jsonb := '[]'::jsonb;
    v_row public.historical_quotation_items;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-extract:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.btrim(p_worker_id),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-extract:v1') THEN
        RAISE EXCEPTION 'Invalid worker extraction attestation.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Worker job lease lost or cancelled.' USING ERRCODE = '40001';
    END IF;

    INSERT INTO public.historical_quotation_extractions (
        document_id,
        company_id,
        extraction_method,
        quotation_reference_raw,
        quotation_date_raw,
        quotation_date_normalized,
        currency_raw,
        currency_normalized,
        project_description,
        customer_summary_redacted,
        quoted_total_raw,
        quoted_total_normalized,
        tax_info_raw,
        tax_rate_normalized,
        discounts_raw,
        requested_advance_raw,
        requested_advance_normalized,
        payment_terms,
        commercial_terms,
        source_locators,
        extraction_warnings,
        raw_extracted_payload,
        financial_inconsistency_flagged,
        financial_inconsistency_details,
        extracted_at,
        updated_at
    )
    VALUES (
        v_job.document_id,
        v_job.company_id,
        COALESCE(NULLIF(p_extraction->>'extraction_method', ''), 'deterministic'),
        NULLIF(p_extraction->>'quotation_reference_raw', ''),
        NULLIF(p_extraction->>'quotation_date_raw', ''),
        (NULLIF(p_extraction->>'quotation_date_normalized', ''))::date,
        NULLIF(p_extraction->>'currency_raw', ''),
        NULLIF(p_extraction->>'currency_normalized', ''),
        NULLIF(p_extraction->>'project_description', ''),
        NULLIF(p_extraction->>'customer_summary_redacted', ''),
        NULLIF(p_extraction->>'quoted_total_raw', ''),
        (NULLIF(p_extraction->>'quoted_total_normalized', ''))::numeric(14, 2),
        NULLIF(p_extraction->>'tax_info_raw', ''),
        (NULLIF(p_extraction->>'tax_rate_normalized', ''))::numeric(5, 2),
        NULLIF(p_extraction->>'discounts_raw', ''),
        NULLIF(p_extraction->>'requested_advance_raw', ''),
        (NULLIF(p_extraction->>'requested_advance_normalized', ''))::numeric(14, 2),
        NULLIF(p_extraction->>'payment_terms', ''),
        COALESCE(p_extraction->'commercial_terms', '[]'::jsonb),
        COALESCE(p_extraction->'source_locators', '{}'::jsonb),
        COALESCE(p_extraction->'extraction_warnings', '[]'::jsonb),
        COALESCE(p_extraction->'raw_extracted_payload', '{}'::jsonb),
        COALESCE((p_extraction->>'financial_inconsistency_flagged')::boolean, false),
        NULLIF(p_extraction->>'financial_inconsistency_details', ''),
        v_now,
        v_now
    )
    ON CONFLICT (document_id) DO UPDATE SET
        extraction_method = EXCLUDED.extraction_method,
        quotation_reference_raw = EXCLUDED.quotation_reference_raw,
        quotation_date_raw = EXCLUDED.quotation_date_raw,
        quotation_date_normalized = EXCLUDED.quotation_date_normalized,
        currency_raw = EXCLUDED.currency_raw,
        currency_normalized = EXCLUDED.currency_normalized,
        project_description = EXCLUDED.project_description,
        customer_summary_redacted = EXCLUDED.customer_summary_redacted,
        quoted_total_raw = EXCLUDED.quoted_total_raw,
        quoted_total_normalized = EXCLUDED.quoted_total_normalized,
        tax_info_raw = EXCLUDED.tax_info_raw,
        tax_rate_normalized = EXCLUDED.tax_rate_normalized,
        discounts_raw = EXCLUDED.discounts_raw,
        requested_advance_raw = EXCLUDED.requested_advance_raw,
        requested_advance_normalized = EXCLUDED.requested_advance_normalized,
        payment_terms = EXCLUDED.payment_terms,
        commercial_terms = EXCLUDED.commercial_terms,
        source_locators = EXCLUDED.source_locators,
        extraction_warnings = EXCLUDED.extraction_warnings,
        raw_extracted_payload = EXCLUDED.raw_extracted_payload,
        financial_inconsistency_flagged = EXCLUDED.financial_inconsistency_flagged,
        financial_inconsistency_details = EXCLUDED.financial_inconsistency_details,
        extracted_at = v_now,
        updated_at = v_now;

    DELETE FROM public.historical_quotation_items i
    WHERE i.company_id = v_job.company_id AND i.document_id = v_job.document_id;

    FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(COALESCE(p_items, '[]'::jsonb)) LOOP
        INSERT INTO public.historical_quotation_items (
            company_id,
            document_id,
            line_index,
            item_category,
            description,
            brand,
            model_number,
            technical_specs,
            normalized_spec_tokens,
            electrical_ratings,
            quantity_raw,
            quantity_normalized,
            unit_raw,
            unit_normalized,
            unit_rate_raw,
            unit_rate_normalized,
            line_amount_raw,
            line_amount_normalized,
            currency_code,
            tax_rate_raw,
            page_number,
            table_index,
            row_index,
            source_locator,
            confidence,
            provenance,
            original_ai_snapshot,
            needs_review,
            missing_value_flags
        )
        VALUES (
            v_job.company_id,
            v_job.document_id,
            v_idx,
            COALESCE(NULLIF(v_item->>'item_category', ''), 'material'),
            pg_catalog.btrim(v_item->>'description'),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'brand', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'model_number', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'technical_specs', '')), ''),
            COALESCE(
                ARRAY(SELECT pg_catalog.jsonb_array_elements_text(v_item->'normalized_spec_tokens')),
                '{}'::text[]
            ),
            COALESCE(v_item->'electrical_ratings', '{}'::jsonb),
            NULLIF(v_item->>'quantity_raw', ''),
            (NULLIF(v_item->>'quantity_normalized', ''))::numeric(14, 4),
            NULLIF(v_item->>'unit_raw', ''),
            NULLIF(v_item->>'unit_normalized', ''),
            NULLIF(v_item->>'unit_rate_raw', ''),
            (NULLIF(v_item->>'unit_rate_normalized', ''))::numeric(14, 2),
            NULLIF(v_item->>'line_amount_raw', ''),
            (NULLIF(v_item->>'line_amount_normalized', ''))::numeric(14, 2),
            COALESCE(NULLIF(v_item->>'currency_code', ''), 'INR'),
            NULLIF(v_item->>'tax_rate_raw', ''),
            (NULLIF(v_item->>'page_number', ''))::integer,
            (NULLIF(v_item->>'table_index', ''))::integer,
            (NULLIF(v_item->>'row_index', ''))::integer,
            NULLIF(v_item->>'source_locator', ''),
            (NULLIF(v_item->>'confidence', ''))::numeric(4, 3),
            COALESCE(NULLIF(v_item->>'provenance', ''), 'deterministic'),
            v_item->'original_ai_snapshot',
            COALESCE((v_item->>'needs_review')::boolean, false),
            COALESCE(v_item->'missing_value_flags', '[]'::jsonb)
        )
        RETURNING * INTO v_row;
        v_inserted_items := v_inserted_items || pg_catalog.jsonb_build_array(pg_catalog.to_jsonb(v_row));
        v_idx := v_idx + 1;
    END LOOP;

    UPDATE public.historical_documents d
    SET
        extraction_status = 'completed',
        document_date = COALESCE((NULLIF(p_extraction->>'quotation_date_normalized', ''))::date, d.document_date),
        source_reference = COALESCE(NULLIF(p_extraction->>'quotation_reference_raw', ''), d.source_reference),
        customer_redacted_summary = NULLIF(p_extraction->>'customer_summary_redacted', ''),
        page_count = p_page_count,
        ocr_used = COALESCE(p_ocr_used, false),
        ocr_status = COALESCE(NULLIF(p_ocr_status, ''), 'not_needed'),
        extraction_confidence = p_extraction_confidence,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;

    UPDATE public.historical_processing_jobs j
    SET
        progress_pct = CASE WHEN j.stage = 'extraction_only' THEN 100 ELSE 65 END,
        status = CASE WHEN j.stage = 'extraction_only' THEN 'completed' ELSE j.status END,
        completed_at = CASE WHEN j.stage = 'extraction_only' THEN v_now ELSE NULL END,
        lease_expires_at = CASE WHEN j.stage = 'extraction_only' THEN NULL ELSE j.lease_expires_at END,
        progress_message = CASE
            WHEN j.stage = 'extraction_only' THEN 'Extraction completed'
            ELSE 'Extraction persisted; indexing chunks'
        END,
        updated_at = v_now
    WHERE j.id = v_job.id;

    IF v_job.stage = 'extraction_only' THEN
        UPDATE public.historical_documents d
        SET processing_status = 'completed', updated_at = v_now
        WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'document_id', v_job.document_id,
        'items', v_inserted_items
    );
END;
$$;

REVOKE ALL ON FUNCTION public.persist_historical_extraction_result(uuid, text, integer, boolean, text, numeric, jsonb, jsonb, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.persist_historical_extraction_result(uuid, text, integer, boolean, text, numeric, jsonb, jsonb, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.persist_historical_chunks_and_embeddings(
    p_job_id uuid,
    p_worker_id text,
    p_chunks jsonb,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_msg text;
    v_job public.historical_processing_jobs;
    v_doc public.historical_documents;
    v_chunk jsonb;
    v_chunk_id uuid;
    v_emb_text text;
    v_count integer := 0;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-index:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.btrim(p_worker_id),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-index:v1') THEN
        RAISE EXCEPTION 'Invalid worker indexing attestation.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Worker job lease lost or cancelled.' USING ERRCODE = '40001';
    END IF;

    SELECT * INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;

    DELETE FROM public.historical_document_chunks c
    WHERE c.company_id = v_job.company_id AND c.document_id = v_job.document_id;

    FOR v_chunk IN SELECT * FROM pg_catalog.jsonb_array_elements(COALESCE(p_chunks, '[]'::jsonb)) LOOP
        INSERT INTO public.historical_document_chunks (
            company_id,
            document_id,
            item_id,
            chunk_index,
            chunk_type,
            source_locator,
            page_number,
            section_title,
            normalized_content,
            exact_codes,
            metadata,
            document_date,
            currency_code,
            review_status
        )
        VALUES (
            v_job.company_id,
            v_job.document_id,
            (NULLIF(v_chunk->>'item_id', ''))::uuid,
            (v_chunk->>'chunk_index')::integer,
            v_chunk->>'chunk_type',
            v_chunk->>'source_locator',
            (NULLIF(v_chunk->>'page_number', ''))::integer,
            NULLIF(v_chunk->>'section_title', ''),
            v_chunk->>'normalized_content',
            COALESCE(
                ARRAY(SELECT pg_catalog.jsonb_array_elements_text(v_chunk->'exact_codes')),
                '{}'::text[]
            ),
            COALESCE(v_chunk->'metadata', '{}'::jsonb),
            COALESCE((NULLIF(v_chunk->>'document_date', ''))::date, v_doc.document_date),
            COALESCE(NULLIF(v_chunk->>'currency_code', ''), 'INR'),
            v_doc.review_status
        )
        RETURNING id INTO v_chunk_id;

        v_emb_text := NULLIF(pg_catalog.btrim(COALESCE(v_chunk->>'embedding_text', '')), '');
        IF v_emb_text IS NOT NULL THEN
            INSERT INTO public.historical_chunk_embeddings (
                company_id,
                document_id,
                chunk_id,
                embedding_model,
                embedding_dimensions,
                embedding_config_version,
                task_type,
                is_normalized,
                embedding
            )
            VALUES (
                v_job.company_id,
                v_job.document_id,
                v_chunk_id,
                COALESCE(NULLIF(v_chunk->>'embedding_model', ''), 'gemini-embedding-001'),
                COALESCE((NULLIF(v_chunk->>'embedding_dimensions', ''))::integer, 1536),
                COALESCE(NULLIF(v_chunk->>'embedding_config_version', ''), 'gemini-embedding-001:d1536:l2:v1'),
                COALESCE(NULLIF(v_chunk->>'task_type', ''), 'RETRIEVAL_DOCUMENT'),
                COALESCE((v_chunk->>'is_normalized')::boolean, true),
                v_emb_text::extensions.vector(1536)
            );
        END IF;

        v_count := v_count + 1;
    END LOOP;

    UPDATE public.historical_documents d
    SET
        indexing_status = 'completed',
        processing_status = 'completed',
        last_error_code = NULL,
        last_error_message = NULL,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;

    UPDATE public.historical_processing_jobs j
    SET
        status = 'completed',
        progress_pct = 100,
        progress_message = 'Completed extraction and indexing',
        completed_at = v_now,
        lease_expires_at = NULL,
        updated_at = v_now
    WHERE j.id = v_job.id;

    RETURN pg_catalog.jsonb_build_object(
        'document_id', v_job.document_id,
        'chunks_persisted', v_count
    );
END;
$$;

REVOKE ALL ON FUNCTION public.persist_historical_chunks_and_embeddings(uuid, text, jsonb, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.persist_historical_chunks_and_embeddings(uuid, text, jsonb, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.fail_historical_processing_job(
    p_job_id uuid,
    p_worker_id text,
    p_error_code text,
    p_error_message text,
    p_retryable boolean,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_msg text;
    v_job public.historical_processing_jobs;
    v_should_retry boolean;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-fail:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.btrim(p_worker_id),
        COALESCE(p_error_code, ''),
        CASE WHEN COALESCE(p_retryable, false) THEN 'true' ELSE 'false' END,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-fail:v1') THEN
        RAISE EXCEPTION 'Invalid worker fail attestation.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Worker job lease lost or cancelled.' USING ERRCODE = '40001';
    END IF;

    v_should_retry := COALESCE(p_retryable, false) AND v_job.attempt_count < v_job.max_attempts;

    UPDATE public.historical_processing_jobs j
    SET
        status = CASE WHEN v_should_retry THEN 'queued' ELSE 'failed' END,
        next_retry_at = CASE
            WHEN v_should_retry
                THEN v_now + pg_catalog.make_interval(secs => 15 * GREATEST(1, j.attempt_count))
            ELSE j.next_retry_at
        END,
        claimed_by_user_id = NULL,
        worker_id = NULL,
        lease_expires_at = NULL,
        last_error_code = pg_catalog.left(COALESCE(p_error_code, 'processing_error'), 80),
        last_error_message = pg_catalog.left(COALESCE(p_error_message, 'Processing failed.'), 600),
        progress_message = CASE
            WHEN v_should_retry THEN 'Retry scheduled after transient error'
            ELSE 'Failed'
        END,
        completed_at = CASE WHEN v_should_retry THEN NULL ELSE v_now END,
        updated_at = v_now
    WHERE j.id = v_job.id
    RETURNING * INTO v_job;

    UPDATE public.historical_documents d
    SET
        processing_status = v_job.status,
        extraction_status = CASE
            WHEN v_job.status = 'failed' AND d.extraction_status = 'processing' THEN 'failed'
            ELSE d.extraction_status
        END,
        indexing_status = CASE
            WHEN v_job.status = 'failed' AND d.indexing_status = 'processing' THEN 'failed'
            ELSE d.indexing_status
        END,
        last_error_code = v_job.last_error_code,
        last_error_message = v_job.last_error_message,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;

    RETURN pg_catalog.to_jsonb(v_job);
END;
$$;

REVOKE ALL ON FUNCTION public.fail_historical_processing_job(uuid, text, text, text, boolean, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.fail_historical_processing_job(uuid, text, text, text, boolean, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.worker_record_ai_usage_begin(
    p_job_id uuid,
    p_request_id uuid,
    p_operation_type text,
    p_provider text,
    p_model text,
    p_reserved_tokens integer,
    p_lease_seconds integer,
    p_expires_at_epoch bigint,
    p_ai_key_id text,
    p_ai_attestation_hmac text,
    p_worker_key_id text,
    p_worker_attestation_hmac text
)
RETURNS public.ai_usage_logs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_worker_uid uuid := auth.uid();
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()))::bigint;
    v_job public.historical_processing_jobs;
    v_settings public.company_ai_settings;
    v_period_start_utc timestamptz;
    v_next_period_start_utc timestamptz;
    v_active_concurrent integer := 0;
    v_monthly_requests integer := 0;
    v_monthly_tokens_committed bigint := 0;
    v_worker_msg text;
    v_ai_msg text;
    v_inserted public.ai_usage_logs;
BEGIN
    IF v_worker_uid IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker authentication required or attestation expired.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_worker_uid
      AND j.lease_expires_at > pg_catalog.now()
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active worker job lease required for delegated AI quota reservation.' USING ERRCODE = '42501';
    END IF;

    IF NOT v_job.external_ai_authorized THEN
        RAISE EXCEPTION 'Tenant did not authorize external AI processing for this historical document.'
            USING ERRCODE = '42501';
    END IF;

    v_worker_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-ai-begin:v1',
        pg_catalog.btrim(p_worker_key_id),
        pg_catalog.lower(v_worker_uid::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(p_request_id::text),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(
        p_worker_key_id,
        v_worker_msg,
        p_worker_attestation_hmac,
        'wirequote:worker-ai-begin:v1'
    ) THEN
        RAISE EXCEPTION 'Invalid worker AI delegation attestation.' USING ERRCODE = '42501';
    END IF;

    v_ai_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-begin:v2',
        pg_catalog.btrim(COALESCE(p_ai_key_id, '')),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(v_job.requested_by::text),
        pg_catalog.lower(p_request_id::text),
        p_operation_type,
        p_provider,
        p_model,
        p_reserved_tokens::text,
        p_lease_seconds::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_ai_usage_attestation_hmac(
        p_ai_key_id,
        v_ai_msg,
        COALESCE(p_ai_attestation_hmac, ''),
        'wirequote:ai-usage-begin:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI usage attestation signature.' USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.company_ai_settings (company_id)
    VALUES (v_job.company_id)
    ON CONFLICT (company_id) DO NOTHING;

    SELECT *
    INTO v_settings
    FROM public.company_ai_settings s
    WHERE s.company_id = v_job.company_id
    FOR UPDATE;

    PERFORM pg_catalog.set_config('wirequote.ai_usage_rpc', '1', true);

    UPDATE public.ai_usage_logs l
    SET
        status = 'timed_out',
        reserved_tokens = 0,
        usage_is_partial = true,
        error_category = COALESCE(l.error_category, 'lease_expired'),
        completed_at = COALESCE(l.completed_at, pg_catalog.now())
    WHERE l.company_id = v_job.company_id
      AND l.status = 'in_progress'
      AND l.lease_expires_at < pg_catalog.now();

    IF NOT v_settings.is_ai_enabled THEN
        RAISE EXCEPTION 'AI features are currently disabled for this company.' USING ERRCODE = '42501';
    END IF;

    SELECT COUNT(*)
    INTO v_active_concurrent
    FROM public.ai_usage_logs l
    WHERE l.company_id = v_job.company_id AND l.status = 'in_progress';

    IF v_active_concurrent >= v_settings.max_concurrent_requests THEN
        RAISE EXCEPTION 'Company concurrent AI request limit (%) reached.', v_settings.max_concurrent_requests
            USING ERRCODE = '42901';
    END IF;

    SELECT bw.period_start_utc, bw.next_period_start_utc
    INTO v_period_start_utc, v_next_period_start_utc
    FROM public._company_ai_billing_window(v_job.company_id) bw;

    SELECT
        COUNT(*) FILTER (WHERE l.status IN ('in_progress', 'succeeded')),
        COALESCE(
            SUM(
                CASE
                    WHEN l.status = 'in_progress' THEN l.reserved_tokens
                    ELSE COALESCE(l.total_tokens, COALESCE(l.input_tokens, 0) + COALESCE(l.output_tokens, 0))
                END
            ),
            0
        )
    INTO v_monthly_requests, v_monthly_tokens_committed
    FROM public.ai_usage_logs l
    WHERE l.company_id = v_job.company_id
      AND l.created_at >= v_period_start_utc
      AND l.created_at < v_next_period_start_utc;

    IF v_monthly_requests >= v_settings.monthly_request_limit THEN
        RAISE EXCEPTION 'Monthly company AI request limit (% requests) exceeded.', v_settings.monthly_request_limit
            USING ERRCODE = '42901';
    END IF;

    IF v_settings.monthly_token_limit IS NOT NULL
       AND (v_monthly_tokens_committed + p_reserved_tokens) > v_settings.monthly_token_limit THEN
        RAISE EXCEPTION 'Monthly company AI token quota (% tokens, committed + reserved) exceeded.',
            v_settings.monthly_token_limit
            USING ERRCODE = '42901';
    END IF;

    INSERT INTO public.ai_usage_logs (
        company_id,
        user_id,
        request_id,
        operation_type,
        provider,
        model,
        reserved_tokens,
        status,
        lease_expires_at
    )
    VALUES (
        v_job.company_id,
        v_job.requested_by,
        p_request_id,
        p_operation_type,
        pg_catalog.btrim(p_provider),
        pg_catalog.btrim(p_model),
        p_reserved_tokens,
        'in_progress',
        pg_catalog.now() + pg_catalog.make_interval(secs => p_lease_seconds)
    )
    RETURNING * INTO v_inserted;

    RETURN v_inserted;
END;
$$;

REVOKE ALL ON FUNCTION public.worker_record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.worker_record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.worker_record_ai_usage_complete(
    p_job_id uuid,
    p_request_id uuid,
    p_status text,
    p_provider text,
    p_model text,
    p_input_tokens integer,
    p_output_tokens integer,
    p_total_tokens integer,
    p_estimated_cost_usd numeric,
    p_attempt_count integer,
    p_usage_is_partial boolean,
    p_duration_ms integer,
    p_error_category text,
    p_expires_at_epoch bigint,
    p_ai_key_id text,
    p_ai_attestation_hmac text,
    p_worker_key_id text,
    p_worker_attestation_hmac text
)
RETURNS public.ai_usage_logs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_worker_uid uuid := auth.uid();
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()))::bigint;
    v_job public.historical_processing_jobs;
    v_worker_msg text;
    v_ai_msg text;
    v_updated public.ai_usage_logs;
BEGIN
    IF v_worker_uid IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker authentication required or attestation expired.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id AND j.claimed_by_user_id = v_worker_uid
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Worker job claim required for delegated AI completion.' USING ERRCODE = '42501';
    END IF;

    v_worker_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-ai-complete:v1',
        pg_catalog.btrim(p_worker_key_id),
        pg_catalog.lower(v_worker_uid::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(p_request_id::text),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(
        p_worker_key_id,
        v_worker_msg,
        p_worker_attestation_hmac,
        'wirequote:worker-ai-complete:v1'
    ) THEN
        RAISE EXCEPTION 'Invalid worker AI completion attestation.' USING ERRCODE = '42501';
    END IF;

    v_ai_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-complete:v2',
        pg_catalog.btrim(COALESCE(p_ai_key_id, '')),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(v_job.requested_by::text),
        pg_catalog.lower(p_request_id::text),
        p_status,
        p_provider,
        p_model,
        COALESCE(p_input_tokens::text, ''),
        COALESCE(p_output_tokens::text, ''),
        COALESCE(p_total_tokens::text, ''),
        COALESCE(pg_catalog.to_char(pg_catalog.round(p_estimated_cost_usd, 6), 'FM999990.000000'), ''),
        p_attempt_count::text,
        CASE WHEN COALESCE(p_usage_is_partial, false) THEN 'true' ELSE 'false' END,
        COALESCE(p_duration_ms::text, ''),
        COALESCE(p_error_category, ''),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_ai_usage_attestation_hmac(
        p_ai_key_id,
        v_ai_msg,
        COALESCE(p_ai_attestation_hmac, ''),
        'wirequote:ai-usage-complete:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI completion attestation.' USING ERRCODE = '42501';
    END IF;

    PERFORM pg_catalog.set_config('wirequote.ai_usage_rpc', '1', true);

    UPDATE public.ai_usage_logs l
    SET
        status = p_status,
        provider = pg_catalog.btrim(p_provider),
        model = pg_catalog.btrim(p_model),
        reserved_tokens = 0,
        input_tokens = p_input_tokens,
        output_tokens = p_output_tokens,
        total_tokens = p_total_tokens,
        estimated_cost_usd = p_estimated_cost_usd,
        attempt_count = p_attempt_count,
        usage_is_partial = COALESCE(p_usage_is_partial, false),
        duration_ms = p_duration_ms,
        error_category = NULLIF(pg_catalog.btrim(COALESCE(p_error_category, '')), ''),
        completed_at = COALESCE(l.completed_at, pg_catalog.now()),
        lease_expires_at = NULL
    WHERE l.company_id = v_job.company_id
      AND l.user_id = v_job.requested_by
      AND l.request_id = p_request_id
      AND l.status = 'in_progress'
    RETURNING * INTO v_updated;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'AI usage request not found or already settled.' USING ERRCODE = '40001';
    END IF;

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.worker_record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.worker_record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text, text, text) TO authenticated;

-- =============================================================================
-- 7. Hybrid Search RPC (Tenant-Scoped FTS + Exact Spec/Code + Vector RRF)
-- =============================================================================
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
                WHEN pg_catalog.array_length(p_exact_terms, 1) IS NOT NULL
                    THEN (
                        SELECT COUNT(*)::double precision
                        FROM pg_catalog.unnest(p_exact_terms) t(term)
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
            CASE WHEN el.vec_similarity IS NOT NULL THEN ROW_NUMBER() OVER (ORDER BY el.vec_similarity DESC, el.chunk_id) ELSE NULL END AS vector_rank
        FROM eligible el
        WHERE el.fts_score > 0
           OR el.exact_score > 0
           OR el.vec_similarity IS NOT NULL
           OR (v_tsq IS NULL AND v_vec_text IS NULL AND pg_catalog.array_length(p_exact_terms, 1) IS NULL)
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
            ORDER BY s.rrf_score DESC, s.vector_similarity DESC NULLS LAST, s.chunk_id
        ),
        '[]'::jsonb
    )
    INTO v_rows
    FROM (
        SELECT *
        FROM scored
        ORDER BY rrf_score DESC, vector_similarity DESC NULLS LAST, chunk_id
        LIMIT v_limit
    ) s;

    RETURN v_rows;
END;
$$;

REVOKE ALL ON FUNCTION public.hybrid_search_historical_chunks(uuid, text, text[], text, text, date, date, text[], text[], integer, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.hybrid_search_historical_chunks(uuid, text, text[], text, text, date, date, text[], text[], integer, integer) TO authenticated;

COMMIT;
