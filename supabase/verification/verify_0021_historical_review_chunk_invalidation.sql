-- WireQuote Phase 4, Milestone 4.2 Review Chunk Invalidation Verification (Migration 0021)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0021_historical_review_chunk_invalidation.sql.

-- =============================================================================
-- PART A: Function Security & Grant Audit (Read-Only)
-- =============================================================================
SELECT
    p.proname AS function_name,
    p.prosecdef AS security_definer,
    pg_catalog.array_to_string(p.proconfig, ', ') AS config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'save_historical_extraction_review',
      'persist_historical_extraction_result',
      'retry_historical_document_job',
      'claim_historical_processing_job'
  )
ORDER BY p.proname;

DO $$
DECLARE
    v_fn text;
    v_secdef boolean;
    v_cfg text[];
BEGIN
    FOREACH v_fn IN ARRAY ARRAY[
        'save_historical_extraction_review',
        'persist_historical_extraction_result',
        'retry_historical_document_job',
        'claim_historical_processing_job'
    ]
    LOOP
        SELECT p.prosecdef, p.proconfig
        INTO v_secdef, v_cfg
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = v_fn;

        ASSERT v_secdef = true, format('%s must remain SECURITY DEFINER', v_fn);
        ASSERT v_cfg IS NOT NULL AND ('search_path=""' = ANY(v_cfg) OR 'search_path=' = ANY(v_cfg)),
            format('%s must lock SET search_path = ''''', v_fn);
        ASSERT NOT pg_catalog.has_function_privilege(
            'anon',
            (SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.proname = v_fn),
            'EXECUTE'
        ), format('%s must not grant EXECUTE to anon', v_fn);
    END LOOP;
END $$;

-- =============================================================================
-- PART B: Transactional Chunk/Embedding Invalidation & Edited Re-Indexing (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_worker uuid := gen_random_uuid();
    v_comp public.companies;
    v_comp_id uuid;
    v_doc_id uuid := gen_random_uuid();
    v_worker_key_id text := 'verify-0021-worker-v1';
    v_worker_secret text := 'verify-0021-worker-signing-secret-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_msg text;
    v_hmac text;
    v_claimed jsonb;
    v_job_id uuid;
    v_ext jsonb;
    v_item_id uuid;
    v_vec_str text;
    v_doc_row public.historical_documents;
    v_retry_res jsonb;
    v_chunk_cnt integer;
    v_emb_cnt integer;
    v_search jsonb;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify21-owner@wirequote.test'),
        (v_worker, 'verify21-worker@wirequote.test');

    INSERT INTO private.worker_attestation_secrets (secret_version, secret_value, is_active)
    VALUES (v_worker_key_id, v_worker_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp := public.create_company_with_owner('Verify 0021 Chunk Invalidation Co');
    v_comp_id := v_comp.id;

    PERFORM public.create_historical_document_with_job(
        v_comp_id, v_doc_id, 'Verify 0021 Invalidation Doc', 'inv.pdf', 'inv.pdf', 'pdf',
        'application/pdf', 1024, repeat('f', 64),
        format('%s/historical/%s/original.pdf', v_comp_id, v_doc_id),
        '2026-07-10', 'WQ-0021', false
    );

    -- indexing_only MUST fail before extraction completes
    v_blocked := false;
    BEGIN
        PERFORM public.retry_historical_document_job(v_comp_id, v_doc_id, 'indexing_only', false);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'retry_historical_document_job(indexing_only) must reject before extraction completes.';

    -- Worker extracts & indexes initial stale rate INR 450.00
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-21', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-21', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_id := ((v_claimed->'job'->>'id'))::uuid;

    v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-21', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ext := public.persist_historical_extraction_result(
        v_job_id, 'worker-21', 1, false, 'not_needed', 0.90,
        jsonb_build_object('extraction_method', 'deterministic', 'quotation_date_normalized', '2026-07-10'),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', '4C 16sqmm XLPE Cable', 'quantity_normalized', 100, 'unit_normalized', 'Mtr', 'unit_rate_normalized', 450.00, 'line_amount_normalized', 45000.00, 'provenance', 'deterministic')),
        v_exp_epoch, v_worker_key_id, v_hmac
    );
    v_item_id := (((v_ext->'items')->0)->>'id')::uuid;

    v_vec_str := '[' || (SELECT string_agg(CASE WHEN g = 1 THEN '1' ELSE '0' END, ',') FROM generate_series(1, 1536) g) || ']';
    v_msg := concat_ws(E'\n', 'wirequote:worker-index:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-21', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    PERFORM public.persist_historical_chunks_and_embeddings(
        v_job_id, 'worker-21',
        jsonb_build_array(jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Row 1', 'page_number', 1, 'normalized_content', '4C 16sqmm XLPE Cable | Unit Rate: INR 450.00', 'exact_codes', jsonb_build_array('4c_16sqmm'), 'embedding_text', v_vec_str)),
        v_exp_epoch, v_worker_key_id, v_hmac
    );

    -- Save review edit changing rate from 450.00 -> 475.00
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_id;
    PERFORM public.save_historical_extraction_review(
        v_comp_id, v_doc_id, v_doc_row.version,
        jsonb_build_object('quotation_date_normalized', '   '),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', '4C 16sqmm XLPE Cable', 'quantity_normalized', 100, 'unit_normalized', 'Mtr', 'unit_rate_normalized', 475.00, 'line_amount_normalized', 47500.00, 'is_edited', true)),
        'Corrected cable unit rate to 475'
    );

    SELECT COUNT(*) INTO v_chunk_cnt FROM public.historical_document_chunks WHERE document_id = v_doc_id;
    SELECT COUNT(*) INTO v_emb_cnt FROM public.historical_chunk_embeddings WHERE document_id = v_doc_id;
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_id;
    ASSERT v_chunk_cnt = 0 AND v_emb_cnt = 0,
        'save_historical_extraction_review MUST delete outdated chunks and cascading embeddings.';
    ASSERT v_doc_row.indexing_status = 'pending' AND v_doc_row.review_status = 'needs_correction',
        'save_historical_extraction_review MUST reset indexing_status = pending.';

    -- Approve before re-indexing: zero stale 450.00 chunks exist to search!
    v_doc_row := public.approve_or_reject_historical_extraction(v_comp_id, v_doc_id, 'approved', v_doc_row.version, 'Approved corrected rates');
    v_search := public.hybrid_search_historical_chunks(v_comp_id, '450.00 cable', ARRAY['4c_16sqmm'], v_vec_str);
    ASSERT jsonb_array_length(v_search) = 0,
        'Search after edit must return zero outdated chunks before re-indexing.';

    -- Queue indexing_only & claim as worker -> must expose edited extraction + items
    v_retry_res := public.retry_historical_document_job(v_comp_id, v_doc_id, 'indexing_only', false);

    -- Saving edits while indexing job is queued must raise 40001
    v_blocked := false;
    BEGIN
        PERFORM public.save_historical_extraction_review(
            v_comp_id, v_doc_id, ((v_retry_res->'document'->>'version'))::integer,
            '{}'::jsonb, '[]'::jsonb, 'Concurrent edit attempt'
        );
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'save_historical_extraction_review must reject while an active/queued job exists.';

    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-21-reidx', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-21-reidx', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    ASSERT (v_claimed->'extraction'->>'extraction_method') = 'human_edited',
        'Claimed indexing_only job must expose human_edited extraction payload.';
    ASSERT ((v_claimed->'items')->0->>'unit_rate_normalized')::numeric = 475.00,
        'Claimed indexing_only job must expose updated unit_rate_normalized = 475.00.';

    v_job_id := ((v_claimed->'job'->>'id'))::uuid;
    v_item_id := (((v_claimed->'items')->0)->>'id')::uuid;
    v_msg := concat_ws(E'\n', 'wirequote:worker-index:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-21-reidx', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    PERFORM public.persist_historical_chunks_and_embeddings(
        v_job_id, 'worker-21-reidx',
        jsonb_build_array(jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Row 1', 'page_number', 1, 'normalized_content', '4C 16sqmm XLPE Cable | Unit Rate: INR 475.00', 'exact_codes', jsonb_build_array('4c_16sqmm'), 'embedding_text', v_vec_str)),
        v_exp_epoch, v_worker_key_id, v_hmac
    );

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_search := public.hybrid_search_historical_chunks(v_comp_id, '16sqmm cable', ARRAY['4c_16sqmm'], v_vec_str);
    ASSERT jsonb_array_length(v_search) = 1
       AND strpos((v_search->0->>'normalized_content'), '475.00') > 0
       AND strpos((v_search->0->>'normalized_content'), '450.00') = 0
       AND (v_search->0->>'review_status') = 'approved',
        'Hybrid search after indexing_only must serve ONLY updated 475.00 approved chunk.';
END $$;

ROLLBACK;
