-- WireQuote Phase 4, Milestone 4.2 Compatibility Fix Verification (Migration 0020)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0020_historical_chunk_item_fk_set_null_fix.sql.

-- =============================================================================
-- PART A: Composite FK Definition & NOT NULL Column Preservation (Read-Only)
-- =============================================================================
SELECT
    c.conname AS constraint_name,
    c.convalidated AS is_validated,
    pg_catalog.pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
WHERE c.conrelid = 'public.historical_document_chunks'::regclass
  AND c.conname = 'fk_hist_chunk_item_company';

DO $$
DECLARE
    v_def text;
BEGIN
    SELECT pg_catalog.pg_get_constraintdef(c.oid)
    INTO v_def
    FROM pg_constraint c
    WHERE c.conrelid = 'public.historical_document_chunks'::regclass
      AND c.conname = 'fk_hist_chunk_item_company'
      AND c.convalidated = true;

    ASSERT v_def IS NOT NULL, 'fk_hist_chunk_item_company must exist and be validated.';
    ASSERT pg_catalog.strpos(v_def, 'ON DELETE SET NULL (item_id)') > 0,
        'fk_hist_chunk_item_company must restrict ON DELETE SET NULL to (item_id).';

    ASSERT EXISTS (
        SELECT 1
        FROM pg_attribute a
        WHERE a.attrelid = 'public.historical_document_chunks'::regclass
          AND a.attname = 'company_id'
          AND a.attnotnull = true
    ), 'historical_document_chunks.company_id must remain NOT NULL.';
END $$;

-- =============================================================================
-- PART B: Transactional Post-Indexing Review Edit & Retry Verification (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_worker uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_comp_b_id uuid;
    v_doc_a uuid := gen_random_uuid();
    v_doc_b uuid := gen_random_uuid();
    v_worker_key_id text := 'verify-0020-worker-v1';
    v_worker_secret text := 'verify-0020-worker-signing-secret-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_msg text;
    v_hmac text;
    v_claimed jsonb;
    v_job_id uuid;
    v_ext jsonb;
    v_item_id uuid;
    v_b_item_id uuid;
    v_vec_str text;
    v_doc_row public.historical_documents;
    v_chunk_row public.historical_document_chunks;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify20-owner@wirequote.test'),
        (v_outsider, 'verify20-out@wirequote.test'),
        (v_worker, 'verify20-worker@wirequote.test');

    INSERT INTO private.worker_attestation_secrets (secret_version, secret_value, is_active)
    VALUES (v_worker_key_id, v_worker_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 0020 Tenant A');
    v_comp_a_id := v_comp_a.id;

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 0020 Tenant B');
    v_comp_b_id := v_comp_b.id;

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_a, 'Verify 0020 Post-Index Review Doc', 'rev.pdf', 'rev.pdf', 'pdf',
        'application/pdf', 1024, repeat('d', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_a),
        '2026-07-05', 'WQ-0020', false
    );

    -- Process full pipeline -> creates historical_quotation_items + linked historical_document_chunks
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-20', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-20', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_id := ((v_claimed->'job'->>'id'))::uuid;

    v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-20', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ext := public.persist_historical_extraction_result(
        v_job_id, 'worker-20', 1, false, 'not_needed', 0.90,
        jsonb_build_object('extraction_method', 'deterministic', 'quotation_date_normalized', '2026-07-05'),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', '4C 16sqmm XLPE Cable', 'quantity_normalized', 100, 'unit_normalized', 'Mtr', 'unit_rate_normalized', 450, 'line_amount_normalized', 45000, 'provenance', 'deterministic')),
        v_exp_epoch, v_worker_key_id, v_hmac
    );
    v_item_id := (((v_ext->'items')->0)->>'id')::uuid;

    v_vec_str := '[' || (SELECT string_agg(CASE WHEN g = 1 THEN '1' ELSE '0' END, ',') FROM generate_series(1, 1536) g) || ']';
    v_msg := concat_ws(E'\n', 'wirequote:worker-index:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-20', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    PERFORM public.persist_historical_chunks_and_embeddings(
        v_job_id, 'worker-20',
        jsonb_build_array(jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Row 1', 'page_number', 1, 'normalized_content', '4C 16sqmm XLPE Cable', 'exact_codes', jsonb_build_array('4c_16sqmm'), 'embedding_text', v_vec_str)),
        v_exp_epoch, v_worker_key_id, v_hmac
    );

    -- 1. Save review edits AFTER chunks already reference item_id -> must succeed & set ONLY item_id = NULL
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_a;
    PERFORM public.save_historical_extraction_review(
        v_comp_a_id, v_doc_a, v_doc_row.version,
        jsonb_build_object('quotation_date_normalized', '   '),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', 'Updated 4C 16sqmm XLPE Cable', 'unit_rate_normalized', 475, 'is_edited', true)),
        'Post-indexing human review'
    );

    SELECT * INTO v_chunk_row FROM public.historical_document_chunks WHERE document_id = v_doc_a LIMIT 1;
    ASSERT v_chunk_row.company_id = v_comp_a_id AND v_chunk_row.item_id IS NULL,
        'Deleting historical_quotation_items must clear only item_id and keep company_id intact.';

    -- 2. Retry full pipeline & re-extract after chunks exist -> must also succeed cleanly
    PERFORM public.retry_historical_document_job(v_comp_a_id, v_doc_a, 'full_pipeline', false);
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-20-r', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-20-r', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_id := ((v_claimed->'job'->>'id'))::uuid;

    v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-20-r', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ext := public.persist_historical_extraction_result(
        v_job_id, 'worker-20-r', 1, false, 'not_needed', 0.90,
        jsonb_build_object('extraction_method', 'deterministic'),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', 'Re-extracted cable', 'provenance', 'deterministic')),
        v_exp_epoch, v_worker_key_id, v_hmac
    );

    -- 3. Composite FK still prevents Tenant A chunk from referencing Tenant B item (23503)
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM public.create_historical_document_with_job(
        v_comp_b_id, v_doc_b, 'Tenant B Doc', 'b.pdf', 'b.pdf', 'pdf',
        'application/pdf', 1024, repeat('e', 64),
        format('%s/historical/%s/original.pdf', v_comp_b_id, v_doc_b),
        '2026-07-05', 'WQ-B', false
    );
    v_b_item_id := gen_random_uuid();
    INSERT INTO public.historical_quotation_items (id, company_id, document_id, line_index, description)
    VALUES (v_b_item_id, v_comp_b_id, v_doc_b, 0, 'Tenant B isolated item');

    v_blocked := false;
    BEGIN
        INSERT INTO public.historical_document_chunks (
            company_id, document_id, item_id, chunk_index, chunk_type, source_locator, normalized_content
        )
        VALUES (
            v_comp_a_id, v_doc_a, v_b_item_id, 99, 'material_item', 'Page 1', 'Cross-tenant item ref'
        );
    EXCEPTION WHEN foreign_key_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Composite FK must still block cross-company (company_id, item_id) links.';
END $$;

ROLLBACK;
