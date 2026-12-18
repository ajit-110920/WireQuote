-- WireQuote Phase 4, Milestone 4.2 Verification Script (Migration 0016)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0016_historical_document_intelligence.sql.

-- =============================================================================
-- PART A: Schema, pgvector, HNSW/GIN Indexes, Storage Bucket, RLS, Grants & Functions
-- =============================================================================

-- A1. Confirm pgvector extension and tables exist with RLS enabled
SELECT
    n.nspname AS schema_name,
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE (
    n.nspname = 'public'
    AND c.relname IN (
        'historical_documents',
        'historical_quotation_extractions',
        'historical_quotation_items',
        'historical_processing_jobs',
        'historical_document_chunks',
        'historical_chunk_embeddings'
    )
)
   OR (n.nspname = 'private' AND c.relname = 'worker_attestation_secrets')
ORDER BY n.nspname, c.relname;

-- A2. Confirm private 'historical-documents' Storage bucket settings
SELECT id, name, public, file_size_limit, allowed_mime_types
FROM storage.buckets
WHERE id = 'historical-documents';

-- A3. Confirm HNSW vector(1536) and GIN FTS/code indexes exist
SELECT
    schemaname,
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('historical_document_chunks', 'historical_chunk_embeddings')
ORDER BY tablename, indexname;

-- A4. Programmatic security & schema assertions (read-only)
DO $$
BEGIN
    ASSERT EXISTS (
        SELECT 1
        FROM pg_extension e
        JOIN pg_namespace n ON n.oid = e.extnamespace
        WHERE e.extname = 'vector' AND n.nspname = 'extensions'
    ), 'pgvector extension must be installed in extensions schema.';

    ASSERT (
        SELECT COUNT(*) = 7
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE (
            (n.nspname = 'public' AND c.relname IN (
                'historical_documents',
                'historical_quotation_extractions',
                'historical_quotation_items',
                'historical_processing_jobs',
                'historical_document_chunks',
                'historical_chunk_embeddings'
            ))
            OR (n.nspname = 'private' AND c.relname = 'worker_attestation_secrets')
        ) AND c.relrowsecurity = true
    ), 'All Milestone 4.2 public tables and private.worker_attestation_secrets must enable RLS.';

    ASSERT EXISTS (
        SELECT 1
        FROM storage.buckets
        WHERE id = 'historical-documents' AND public = false AND file_size_limit = 26214400
    ), 'historical-documents bucket must be private with 25 MB file size limit.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.role_table_grants
        WHERE table_schema = 'public'
          AND grantee IN ('PUBLIC', 'anon', 'authenticated')
          AND table_name IN (
              'historical_documents',
              'historical_quotation_extractions',
              'historical_quotation_items',
              'historical_processing_jobs',
              'historical_document_chunks',
              'historical_chunk_embeddings'
          )
          AND privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
    ), 'Direct client writes must be revoked on all historical document intelligence tables.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.role_table_grants
        WHERE table_schema = 'private'
          AND table_name = 'worker_attestation_secrets'
          AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
    ), 'private.worker_attestation_secrets must revoke all API grants.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE (
            (n.nspname = 'public' AND p.proname IN (
                '_is_valid_historical_object_path',
                '_can_worker_read_historical_document',
                'create_historical_document_with_job',
                'retry_historical_document_job',
                'cancel_historical_document_job',
                'save_historical_extraction_review',
                'approve_or_reject_historical_extraction',
                'set_historical_document_active_state',
                'delete_historical_document',
                'claim_historical_processing_job',
                'heartbeat_historical_processing_job',
                'persist_historical_extraction_result',
                'persist_historical_chunks_and_embeddings',
                'fail_historical_processing_job',
                'worker_record_ai_usage_begin',
                'worker_record_ai_usage_complete',
                'hybrid_search_historical_chunks'
            ))
            OR (n.nspname = 'private' AND p.proname = '_verify_worker_attestation_hmac')
        )
          AND (p.prosecdef = false OR p.proconfig IS NULL OR NOT ('search_path=' = ANY(p.proconfig) OR 'search_path=""' = ANY(p.proconfig)))
    ), 'All Milestone 4.2 SECURITY DEFINER functions must lock search_path.';
END $$;

-- =============================================================================
-- PART B: Transactional Security, Key Isolation, Queue & Search (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_worker uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_comp_b_id uuid;
    v_doc_a uuid := gen_random_uuid();
    v_doc_dup uuid := gen_random_uuid();
    v_doc_b uuid := gen_random_uuid();
    v_worker_key_id text := 'verify-0016-worker-v1';
    v_worker_secret text := 'verify-0016-worker-signing-secret-32chars!';
    v_ai_key_id text := 'verify-0016-ai-v1';
    v_ai_secret text := 'verify-0016-ai-signing-secret-only-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_msg text;
    v_hmac text;
    v_ai_msg text;
    v_ai_hmac text;
    v_created jsonb;
    v_claimed jsonb;
    v_job_id uuid;
    v_ext_res jsonb;
    v_item_id uuid;
    v_idx_res jsonb;
    v_vec_str text;
    v_search jsonb;
    v_blocked boolean;
    v_cross_count integer;
    v_req_id uuid := gen_random_uuid();
    v_doc_row public.historical_documents;
    v_del jsonb;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify42-owner@wirequote.test'),
        (v_estimator, 'verify42-est@wirequote.test'),
        (v_viewer, 'verify42-view@wirequote.test'),
        (v_outsider, 'verify42-out@wirequote.test'),
        (v_worker, 'verify42-worker@wirequote.test');

    INSERT INTO private.worker_attestation_secrets (secret_version, secret_value, is_active)
    VALUES (v_worker_key_id, v_worker_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    INSERT INTO private.ai_usage_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_ai_key_id, v_ai_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    -- Tenant A setup
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 4.2 Tenant A');
    v_comp_a_id := v_comp_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a_id, v_estimator, 'estimator', true),
        (v_comp_a_id, v_viewer, 'viewer', true);

    -- Tenant B setup
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 4.2 Tenant B');
    v_comp_b_id := v_comp_b.id;

    -- 1. Same SHA-256 allowed across Tenant A and Tenant B, blocked within Tenant A
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_created := public.create_historical_document_with_job(
        v_comp_a_id, v_doc_a, 'Verify Historical BOQ 4C 16sqmm', 'boq.pdf', 'boq.pdf', 'pdf',
        'application/pdf', 2048, repeat('a', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_a),
        '2026-06-15', 'WQ-HIST-001', true
    );
    v_job_id := ((v_created->'job'->>'id'))::uuid;

    v_blocked := false;
    BEGIN
        PERFORM public.create_historical_document_with_job(
            v_comp_a_id, v_doc_dup, 'Duplicate Inside Tenant A', 'boq2.pdf', 'boq2.pdf', 'pdf',
            'application/pdf', 2048, repeat('a', 64),
            format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_dup),
            '2026-06-15', 'WQ-HIST-DUP', false
        );
    EXCEPTION WHEN unique_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Duplicate SHA-256 inside the same company must be rejected.';

    -- Cross-tenant identical SHA-256 succeeds cleanly without revealing Tenant A existence
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM public.create_historical_document_with_job(
        v_comp_b_id, v_doc_b, 'Tenant B Same File', 'boq.pdf', 'boq.pdf', 'pdf',
        'application/pdf', 2048, repeat('a', 64),
        format('%s/historical/%s/original.pdf', v_comp_b_id, v_doc_b),
        '2026-06-15', 'B-001', false
    );

    -- 2. Worker key isolation: AI key CANNOT claim worker jobs
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_ai_key_id, lower(v_worker::text), 'worker-verify-1', '120', '2', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_ai_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.claim_historical_processing_job('worker-verify-1', 120, 2, v_exp_epoch, v_ai_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'AI signing key must NEVER authorize worker job claiming.';

    -- 3. Valid Worker claim -> scoped storage access check -> delegated AI quota accounting
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-verify-1', '120', '2', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-verify-1', 120, 2, v_exp_epoch, v_worker_key_id, v_hmac);
    ASSERT v_claimed IS NOT NULL, 'Worker claim should return Tenant A queued job.';

    -- Storage policy grants worker read ONLY for actively leased job object
    ASSERT public._can_worker_read_historical_document(format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_a)) = true,
        'Active worker holding lease must be authorized to read claimed historical document object.';
    ASSERT public._can_worker_read_historical_document(format('%s/historical/%s/original.pdf', v_comp_b_id, v_doc_b)) = false,
        'Worker must NOT read non-claimed company documents.';

    -- Delegated AI quota accounting enforces both HMACs & active lease
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_id::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_id::text), 'structured_generation', 'gemini', 'gemini-4-hydrogen', '300', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_id, 'structured_generation', 'gemini', 'gemini-4-hydrogen', 300, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);

    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_id::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_id::text), 'succeeded', 'gemini', 'gemini-4-hydrogen', '100', '50', '150', '', '1', 'false', '450', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req_id, 'succeeded', 'gemini', 'gemini-4-hydrogen', 100, 50, 150, NULL, 1, false, 450, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);

    -- 4. Persist extraction + chunks/1536-dim embedding + verify lease revoked after completion
    v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-verify-1', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ext_res := public.persist_historical_extraction_result(
        v_job_id, 'worker-verify-1', 2, false, 'not_needed', 0.92,
        jsonb_build_object('extraction_method', 'deterministic', 'quotation_reference_raw', 'WQ-HIST-001', 'quotation_date_normalized', '2026-06-15', 'currency_normalized', 'INR', 'quoted_total_normalized', 45000.00),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', '4 Core 16 sq mm Copper Armoured Cable XLPE', 'normalized_spec_tokens', jsonb_build_array('4c', '16sqmm', 'armoured'), 'quantity_normalized', 100, 'unit_normalized', 'Mtr', 'unit_rate_normalized', 450.00, 'line_amount_normalized', 45000.00, 'page_number', 1, 'source_locator', 'Page 1, Table 1, Row 1', 'provenance', 'deterministic')),
        v_exp_epoch, v_worker_key_id, v_hmac
    );
    v_item_id := (((v_ext_res->'items')->0)->>'id')::uuid;

    v_vec_str := '[' || (SELECT string_agg(CASE WHEN g = 1 THEN '1' ELSE '0' END, ',') FROM generate_series(1, 1536) g) || ']';
    v_msg := concat_ws(E'\n', 'wirequote:worker-index:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-verify-1', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_idx_res := public.persist_historical_chunks_and_embeddings(
        v_job_id, 'worker-verify-1',
        jsonb_build_array(jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Table 1, Row 1', 'page_number', 1, 'normalized_content', '4 Core 16 sq mm Copper Armoured Cable XLPE | Qty 100 Mtr | Rate INR 450.00', 'exact_codes', jsonb_build_array('4c', '16sqmm'), 'embedding_text', v_vec_str)),
        v_exp_epoch, v_worker_key_id, v_hmac
    );
    ASSERT (v_idx_res->>'chunks_persisted')::integer = 1, 'Chunk & 1536-dim embedding must persist cleanly.';
    ASSERT public._can_worker_read_historical_document(format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_a)) = false,
        'Worker storage read access must revoke immediately after job completion.';

    -- 5. Estimator/Viewer RBAC & Hybrid Search Cross-Tenant Isolation
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    v_blocked := false;
    BEGIN
        PERFORM public.approve_or_reject_historical_extraction(v_comp_a_id, v_doc_a, 'approved', 4, 'Estimator attempt');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT approve or reject historical extractions.';

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_a;
    v_doc_row := public.approve_or_reject_historical_extraction(v_comp_a_id, v_doc_a, 'approved', v_doc_row.version, 'Approved by owner');
    ASSERT v_doc_row.review_status = 'approved';

    v_search := public.hybrid_search_historical_chunks(
        v_comp_a_id, '4 core 16 sq mm armoured cable', ARRAY['4c', '16sqmm'], v_vec_str,
        'gemini-embedding-001:d1536:l2:v1', NULL, NULL, NULL, ARRAY['approved'], 10, 60
    );
    ASSERT jsonb_array_length(v_search) = 1, 'Hybrid search should return Tenant A approved chunk.';

    -- Cross-tenant outsider search must be rejected
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_blocked := false;
    BEGIN
        PERFORM public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY['16sqmm'], v_vec_str);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Outsider hybrid search on Tenant A must fail.';

    SET LOCAL ROLE authenticated;
    SELECT COUNT(*) INTO v_cross_count FROM public.historical_documents WHERE company_id = v_comp_a_id;
    ASSERT v_cross_count = 0, 'Outsider RLS SELECT on Tenant A historical_documents must return 0 rows.';
    RESET ROLE;

    -- Clean authorized deletion RPC check inside rolled-back transaction
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_del := public.delete_historical_document(v_comp_a_id, v_doc_a);
    ASSERT (v_del->>'deleted_id')::uuid = v_doc_a, 'Owner authorized permanent delete RPC must succeed cleanly.';
END $$;

ROLLBACK;
