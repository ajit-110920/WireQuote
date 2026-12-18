-- WireQuote Phase 4, Milestone 4.2 Compatibility Fix Verification (Migration 0018)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0018_historical_hybrid_search_runtime_fix.sql.

-- =============================================================================
-- PART A: Function Signature, Grants, Security & Query Alignment Checks (Read-Only)
-- =============================================================================

SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS signature,
    pg_catalog.pg_get_function_result(p.oid) AS return_type,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'hybrid_search_historical_chunks';

DO $$
DECLARE
    v_oid oid;
    v_src text;
BEGIN
    SELECT p.oid, p.prosrc
    INTO v_oid, v_src
    FROM pg_proc p
    JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public'
      AND p.proname = 'hybrid_search_historical_chunks';

    ASSERT v_oid IS NOT NULL, 'public.hybrid_search_historical_chunks must exist.';

    ASSERT EXISTS (
        SELECT 1
        FROM pg_proc p
        WHERE p.oid = v_oid
          AND p.prosecdef = true
          AND p.proconfig IS NOT NULL
          AND ('search_path=' = ANY(p.proconfig) OR 'search_path=""' = ANY(p.proconfig))
    ), 'hybrid_search_historical_chunks must be SECURITY DEFINER with locked search_path.';

    ASSERT pg_catalog.strpos(v_src, 's.vector_similarity') = 0
       AND pg_catalog.strpos(v_src, 'ORDER BY rrf_score DESC, vector_similarity') = 0,
        'Invalid ORDER BY references to vector_similarity must be removed.';

    ASSERT pg_catalog.strpos(v_src, 's.vec_similarity DESC NULLS LAST') > 0
       AND pg_catalog.strpos(v_src, 'ORDER BY rrf_score DESC, vec_similarity DESC NULLS LAST') > 0
       AND pg_catalog.strpos(v_src, 'el.vec_similarity DESC NULLS LAST') > 0,
        'All vector ORDER BY clauses must reference vec_similarity with NULLS LAST.';

    ASSERT pg_catalog.strpos(v_src, '''vector_similarity'', s.vec_similarity') > 0,
        'Public JSON key vector_similarity must be preserved cleanly.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name = 'hybrid_search_historical_chunks'
          AND grantee IN ('PUBLIC', 'anon')
    ), 'PUBLIC and anon must NOT have EXECUTE privilege on hybrid_search_historical_chunks.';

    ASSERT EXISTS (
        SELECT 1
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name = 'hybrid_search_historical_chunks'
          AND grantee = 'authenticated'
          AND privilege_type = 'EXECUTE'
    ), 'authenticated role must have EXECUTE privilege on hybrid_search_historical_chunks.';
END $$;

-- =============================================================================
-- PART B: Transactional 14-Scenario Hybrid Search Verification (ROLLBACK)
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
    v_doc_approved uuid := gen_random_uuid();
    v_doc_unreviewed uuid := gen_random_uuid();
    v_doc_archived uuid := gen_random_uuid();
    v_doc_rejected uuid := gen_random_uuid();
    v_worker_key_id text := 'verify-0018-worker-v1';
    v_worker_secret text := 'verify-0018-worker-signing-secret-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_msg text;
    v_hmac text;
    v_claimed jsonb;
    v_job_id uuid;
    v_ext jsonb;
    v_item_id uuid;
    v_vec_q1 text;
    v_vec_q2 text;
    v_res jsonb;
    v_first jsonb;
    v_blocked boolean;
    v_doc_row public.historical_documents;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify18-owner@wirequote.test'),
        (v_outsider, 'verify18-out@wirequote.test'),
        (v_worker, 'verify18-worker@wirequote.test');

    INSERT INTO private.worker_attestation_secrets (secret_version, secret_value, is_active)
    VALUES (v_worker_key_id, v_worker_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 0018 Tenant A');
    v_comp_a_id := v_comp_a.id;

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 0018 Tenant B');

    -- Vectors matching 1536 dims (dim 1 vs dim 2 orthogonal unit vectors)
    v_vec_q1 := '[' || (SELECT string_agg(CASE WHEN g = 1 THEN '1' ELSE '0' END, ',') FROM generate_series(1, 1536) g) || ']';
    v_vec_q2 := '[' || (SELECT string_agg(CASE WHEN g = 2 THEN '1' ELSE '0' END, ',') FROM generate_series(1, 1536) g) || ']';

    -- Create 4 documents in Tenant A (approved, unreviewed-no-embedding, archived, rejected)
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_approved, 'Approved 4C 16sqmm Estimate', 'a.pdf', 'a.pdf', 'pdf',
        'application/pdf', 1024, repeat('1', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_approved),
        '2026-06-15', 'REF-0018-APP', false
    );
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_unreviewed, 'Unreviewed 4C 16sqmm No Vector', 'b.pdf', 'b.pdf', 'pdf',
        'application/pdf', 1024, repeat('2', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_unreviewed),
        '2026-05-10', 'REF-0018-UNR', false
    );
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_archived, 'Archived 4C 16sqmm Estimate', 'c.pdf', 'c.pdf', 'pdf',
        'application/pdf', 1024, repeat('3', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_archived),
        '2026-06-20', 'REF-0018-ARC', false
    );
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_rejected, 'Rejected 4C 16sqmm Estimate', 'd.pdf', 'd.pdf', 'pdf',
        'application/pdf', 1024, repeat('4', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_rejected),
        '2026-06-25', 'REF-0018-REJ', false
    );

    -- Process all 4 documents via worker claims (setting up embeddings selectively)
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    FOR i IN 1..4 LOOP
        v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-verify-18', '120', '5', v_exp_epoch::text);
        v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
        v_claimed := public.claim_historical_processing_job('worker-verify-18', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
        ASSERT v_claimed IS NOT NULL, 'Expected queued document for worker verify 0018.';
        v_job_id := ((v_claimed->'job'->>'id'))::uuid;

        v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-verify-18', v_exp_epoch::text);
        v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
        v_ext := public.persist_historical_extraction_result(
            v_job_id, 'worker-verify-18', 1, false, 'not_needed', 0.90,
            jsonb_build_object('extraction_method', 'deterministic'),
            jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', '4 Core 16 sq mm Copper Armoured Cable XLPE', 'quantity_normalized', 50, 'unit_normalized', 'Mtr', 'unit_rate_normalized', 450.00, 'line_amount_normalized', 22500.00, 'page_number', 1, 'source_locator', 'Page 1, Table 1, Row 1', 'provenance', 'deterministic')),
            v_exp_epoch, v_worker_key_id, v_hmac
        );
        v_item_id := (((v_ext->'items')->0)->>'id')::uuid;

        v_msg := concat_ws(E'\n', 'wirequote:worker-index:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-verify-18', v_exp_epoch::text);
        v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);

        IF ((v_claimed->'document'->>'id'))::uuid = v_doc_unreviewed THEN
            -- Doc without embeddings + extra chunk for tie-breaking checks (chunk_index 0 and 1, chunk_type commercial_terms)
            PERFORM public.persist_historical_chunks_and_embeddings(
                v_job_id, 'worker-verify-18',
                jsonb_build_array(
                    jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Row 1', 'page_number', 1, 'normalized_content', '4 Core 16 sq mm Copper Armoured Cable XLPE Unreviewed', 'exact_codes', jsonb_build_array('4c_16sqmm', 'xlpe')),
                    jsonb_build_object('chunk_index', 1, 'chunk_type', 'commercial_terms', 'source_locator', 'Page 1, Terms', 'page_number', 1, 'normalized_content', 'Delivery schedule transformer switchgear terms', 'exact_codes', jsonb_build_array('terms'))
                ),
                v_exp_epoch, v_worker_key_id, v_hmac
            );
        ELSE
            PERFORM public.persist_historical_chunks_and_embeddings(
                v_job_id, 'worker-verify-18',
                jsonb_build_array(
                    jsonb_build_object('item_id', v_item_id, 'chunk_index', 0, 'chunk_type', 'material_item', 'source_locator', 'Page 1, Row 1', 'page_number', 1, 'normalized_content', '4 Core 16 sq mm Copper Armoured Cable XLPE Approved', 'exact_codes', jsonb_build_array('4c_16sqmm', '4c', '16sqmm'), 'embedding_text', v_vec_q1),
                    jsonb_build_object('chunk_index', 1, 'chunk_type', 'labour_service_item', 'source_locator', 'Page 1, Row 2', 'page_number', 1, 'normalized_content', 'Substation earthing pit copper strip termination', 'exact_codes', jsonb_build_array('earthing'), 'embedding_text', v_vec_q2)
                ),
                v_exp_epoch, v_worker_key_id, v_hmac
            );
        END IF;
    END LOOP;

    -- Apply review statuses & archive state via authorized user RPCs
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_approved;
    PERFORM public.approve_or_reject_historical_extraction(v_comp_a_id, v_doc_approved, 'approved', v_doc_row.version, 'Approved baseline');

    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_rejected;
    PERFORM public.approve_or_reject_historical_extraction(v_comp_a_id, v_doc_rejected, 'rejected', v_doc_row.version, 'Rejected bad scan');

    PERFORM public.set_historical_document_active_state(v_comp_a_id, v_doc_archived, false);

    -- 1. Full-text-only search (archived & rejected excluded automatically)
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY[]::text[], NULL);
    ASSERT jsonb_array_length(v_res) = 2, 'FTS-only search must match only active non-rejected docs (2 rows).';
    ASSERT ((v_res->0)->>'vector_similarity') IS NULL, 'FTS-only search must emit NULL vector_similarity.';

    -- 2. Exact electrical specification search
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, '', ARRAY['4c_16sqmm'], NULL);
    ASSERT jsonb_array_length(v_res) = 2 AND ((v_res->0)->>'exact_rank')::integer = 1;

    -- 3. Vector-only search (returns embedded chunks ordered by vec_similarity)
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, '', ARRAY[]::text[], v_vec_q1);
    ASSERT jsonb_array_length(v_res) = 2, 'Vector-only search must exclude missing embeddings and archived/rejected docs.';
    ASSERT (((v_res->0)->>'document_id')::uuid = v_doc_approved AND ((v_res->0)->>'vector_rank')::integer = 1);
    ASSERT (((v_res->0)->>'vector_similarity')::double precision > ((v_res->1)->>'vector_similarity')::double precision);

    -- 4 & 5 & 6. Combined hybrid search with BOTH missing-embedding and embedded matches
    -- Embedded approved match MUST still get vector_rank = 1 (NOT shifted by missing-embedding doc)
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY['4c_16sqmm'], v_vec_q1);
    ASSERT jsonb_array_length(v_res) = 3;
    v_first := v_res->0;
    ASSERT (v_first->>'document_id')::uuid = v_doc_approved
       AND (v_first->>'vector_rank')::integer = 1
       AND (v_first->>'vector_similarity') IS NOT NULL
       AND ((v_res->1)->>'vector_similarity') IS NULL
       AND ((v_res->2)->>'vector_rank')::integer = 2,
        'Embedded row must receive vector_rank=1 even when unembedded rows also match FTS/exact.';

    -- 7 & 14. Deterministic tie-breaking + public JSON key contract
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY['4c_16sqmm'], NULL);
    ASSERT (((v_res->0)->>'rrf_score')::double precision > ((v_res->1)->>'rrf_score')::double precision)
        OR (((v_res->0)->>'chunk_id') < ((v_res->1)->>'chunk_id')),
        'Hybrid ordering must break equal RRF ties deterministically by chunk_id.';
    ASSERT (v_res->0 ? 'vector_similarity')
       AND (v_res->0 ? 'rrf_score')
       AND (v_res->0 ? 'fts_rank')
       AND (v_res->0 ? 'exact_rank')
       AND (v_res->0 ? 'vector_rank')
       AND (v_res->0 ? 'chunk_id')
       AND (v_res->0 ? 'document_title');

    -- 8. Result limits
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY[]::text[], NULL, 'gemini-embedding-001:d1536:l2:v1', NULL, NULL, NULL, NULL, 1, 60);
    ASSERT jsonb_array_length(v_res) = 1, 'p_limit = 1 must strictly return 1 result.';

    -- 9. Date range & chunk_type filters
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, '', ARRAY[]::text[], NULL, 'gemini-embedding-001:d1536:l2:v1', '2026-06-01', '2026-06-30', ARRAY['labour_service_item'], NULL, 10, 60);
    ASSERT jsonb_array_length(v_res) = 1 AND ((v_res->0)->>'chunk_type') = 'labour_service_item';

    -- 10 & 13. Review status filters & archived/rejected isolation
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY['4c_16sqmm'], NULL, 'gemini-embedding-001:d1536:l2:v1', NULL, NULL, NULL, ARRAY['approved'], 10, 60);
    ASSERT jsonb_array_length(v_res) = 1 AND ((v_res->0)->>'document_id')::uuid = v_doc_approved;

    -- Explicitly requesting rejected must still return 0 because d.review_status <> 'rejected'
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY[]::text[], NULL, 'gemini-embedding-001:d1536:l2:v1', NULL, NULL, NULL, ARRAY['rejected'], 10, 60);
    ASSERT jsonb_array_length(v_res) = 0, 'Rejected documents must never appear in hybrid search.';

    -- 11. Empty search results return '[]'::jsonb (non-null)
    v_res := public.hybrid_search_historical_chunks(v_comp_a_id, 'nonexistentxyz999token', ARRAY[]::text[], NULL);
    ASSERT v_res = '[]'::jsonb, 'No-match search must return empty JSON array.';

    -- 12. Cross-tenant outsider isolation
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_blocked := false;
    BEGIN
        PERFORM public.hybrid_search_historical_chunks(v_comp_a_id, 'armoured cable', ARRAY['4c_16sqmm'], v_vec_q1);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Outsider hybrid search on Tenant A must fail with insufficient_privilege.';
END $$;

ROLLBACK;
