-- WireQuote Phase 4, Milestone 4.2 Security Hardening Verification (Migration 0019)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0019_historical_worker_security_hardening.sql.

-- =============================================================================
-- PART A: Function Security, Signatures, Grants & Search Path Inspection
-- =============================================================================
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS signature,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'heartbeat_historical_processing_job',
      'worker_record_ai_usage_begin',
      'save_historical_extraction_review'
  )
ORDER BY p.proname;

DO $$
BEGIN
    ASSERT (
        SELECT COUNT(*) = 3
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname IN (
              'heartbeat_historical_processing_job',
              'worker_record_ai_usage_begin',
              'save_historical_extraction_review'
          )
          AND p.prosecdef = true
          AND p.proconfig IS NOT NULL
          AND ('search_path=' = ANY(p.proconfig) OR 'search_path=""' = ANY(p.proconfig))
    ), 'All three Migration 0019 hardened RPCs must be SECURITY DEFINER with locked search_path.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name IN (
              'heartbeat_historical_processing_job',
              'worker_record_ai_usage_begin',
              'save_historical_extraction_review'
          )
          AND grantee IN ('PUBLIC', 'anon')
    ), 'PUBLIC and anon must NOT hold EXECUTE privilege on Migration 0019 RPCs.';

    ASSERT (
        SELECT COUNT(*) = 3
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name IN (
              'heartbeat_historical_processing_job',
              'worker_record_ai_usage_begin',
              'save_historical_extraction_review'
          )
          AND grantee = 'authenticated'
          AND privilege_type = 'EXECUTE'
    ), 'authenticated role must hold EXECUTE privilege on all three Migration 0019 RPCs.';
END $$;

-- =============================================================================
-- PART B: Transactional Worker Heartbeat, AI Begin Guards & Date Validation (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_worker uuid := gen_random_uuid();
    v_worker2 uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_doc_hb uuid := gen_random_uuid();
    v_doc_cancel uuid := gen_random_uuid();
    v_doc_review uuid := gen_random_uuid();
    v_job_id uuid;
    v_job_cancel_id uuid;
    v_worker_key_id text := 'verify-0019-worker-v1';
    v_worker_secret text := 'verify-0019-worker-signing-secret-32chars!';
    v_ai_key_id text := 'verify-0019-ai-v1';
    v_ai_secret text := 'verify-0019-ai-signing-secret-only-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_msg text;
    v_hmac text;
    v_ai_msg text;
    v_ai_hmac text;
    v_claimed jsonb;
    v_hb jsonb;
    v_req1 uuid := gen_random_uuid();
    v_req_bad uuid := gen_random_uuid();
    v_req_inter uuid := gen_random_uuid();
    v_log public.ai_usage_logs;
    v_doc_row public.historical_documents;
    v_ext_row public.historical_quotation_extractions;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify19-owner@wirequote.test'),
        (v_outsider, 'verify19-out@wirequote.test'),
        (v_worker, 'verify19-worker@wirequote.test'),
        (v_worker2, 'verify19-worker2@wirequote.test');

    INSERT INTO private.worker_attestation_secrets (secret_version, secret_value, is_active)
    VALUES (v_worker_key_id, v_worker_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    INSERT INTO private.ai_usage_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_ai_key_id, v_ai_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 0019 Tenant A');
    v_comp_a_id := v_comp_a.id;
    PERFORM public.upsert_company_ai_settings(v_comp_a_id, true, 50, 1000, 1);

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 0019 Tenant B');

    -- Queue jobs in Tenant A
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_hb, 'Verify 0019 Heartbeat Doc', 'hb.pdf', 'hb.pdf', 'pdf',
        'application/pdf', 1024, repeat('a', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_hb),
        '2026-07-01', 'WQ-0019-HB', true
    );
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_cancel, 'Verify 0019 Cancel Doc', 'cn.pdf', 'cn.pdf', 'pdf',
        'application/pdf', 1024, repeat('b', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_cancel),
        '2026-07-02', 'WQ-0019-CN', false
    );
    PERFORM public.create_historical_document_with_job(
        v_comp_a_id, v_doc_review, 'Verify 0019 Review Date Doc', 'rv.pdf', 'rv.pdf', 'pdf',
        'application/pdf', 1024, repeat('c', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_review),
        '2026-06-15', 'WQ-0019-RV', false
    );

    -- 1. Valid worker claim + valid heartbeat renewal
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-19-a', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-19-a', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_id := ((v_claimed->'job'->>'id'))::uuid;

    v_msg := concat_ws(E'\n', 'wirequote:worker-heartbeat:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-19-a', '180', '35', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_hb := public.heartbeat_historical_processing_job(v_job_id, 'worker-19-a', 180, 35, 'Parsing layout', v_exp_epoch, v_worker_key_id, v_hmac);
    ASSERT (v_hb->>'progress_pct')::integer = 35;

    -- Unauthorized worker (different worker_id under same UID, AND different UID) rejected
    v_msg := concat_ws(E'\n', 'wirequote:worker-heartbeat:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-19-spoof', '180', '40', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.heartbeat_historical_processing_job(v_job_id, 'worker-19-spoof', 180, 40, 'Spoof', v_exp_epoch, v_worker_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Different worker_id under same worker account must NOT renew another worker lease.';

    PERFORM set_config('request.jwt.claim.sub', v_worker2::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-heartbeat:v1', v_worker_key_id, lower(v_worker2::text), lower(v_job_id::text), 'worker-19-a', '180', '40', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.heartbeat_historical_processing_job(v_job_id, 'worker-19-a', 180, 40, 'Unauthorized', v_exp_epoch, v_worker_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Different worker UID must NOT renew lease.';

    -- 2. Valid worker_record_ai_usage_begin validation guards (22023 / 23505 / 42901)
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);

    -- Invalid lease duration (< 60) -> 22023
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_bad, 'embedding', 'gemini', 'gemini-embedding-001', 100, 30, v_exp_epoch, v_ai_key_id, 'sig', v_worker_key_id, 'wsig');
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'worker_record_ai_usage_begin must reject lease_seconds < 60 at DB level.';

    -- Negative reserved_tokens -> 22023
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_bad, 'embedding', 'gemini', 'gemini-embedding-001', -5, 90, v_exp_epoch, v_ai_key_id, 'sig', v_worker_key_id, 'wsig');
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'worker_record_ai_usage_begin must reject negative reserved_tokens at DB level.';

    -- Unsupported operation type -> 22023
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_bad, 'invalid_op', 'gemini', 'gemini-embedding-001', 50, 90, v_exp_epoch, v_ai_key_id, 'sig', v_worker_key_id, 'wsig');
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'worker_record_ai_usage_begin must reject unsupported operation_type at DB level.';

    -- Blank provider / newline metadata -> 22023
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_bad, 'embedding', '   ', 'gemini-embedding-001', 50, 90, v_exp_epoch, v_ai_key_id, 'sig', v_worker_key_id, 'wsig');
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'worker_record_ai_usage_begin must reject blank provider.';

    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_bad, 'embedding', 'gemini', E'bad\nmodel', 50, 90, v_exp_epoch, v_ai_key_id, 'sig', v_worker_key_id, 'wsig');
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'worker_record_ai_usage_begin must reject newline characters in metadata.';

    -- Valid worker AI begin succeeds & duplicate request_id raises 23505
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req1::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req1::text), 'embedding', 'gemini', 'gemini-embedding-001', '200', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.worker_record_ai_usage_begin(v_job_id, v_req1, 'embedding', 'gemini', 'gemini-embedding-001', 200, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    ASSERT v_log.status = 'in_progress' AND v_log.reserved_tokens = 200;

    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req1, 'embedding', 'gemini', 'gemini-embedding-001', 200, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN unique_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Duplicate request_id on worker_record_ai_usage_begin must raise 23505.';

    -- Complete v_req1 & confirm existing interactive AI remains compatible
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req1::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req1::text), 'succeeded', 'gemini', 'gemini-embedding-001', '40', '0', '40', '', '1', 'false', '100', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req1, 'succeeded', 'gemini', 'gemini-embedding-001', 40, 0, 40, NULL, 1, false, 100, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_inter::text), 'smoke_test', 'gemini', 'gemini-4-hydrogen', '100', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_inter, 'smoke_test', 'gemini', 'gemini-4-hydrogen', 100, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_inter::text), 'succeeded', 'gemini', 'gemini-4-hydrogen', '10', '5', '15', '', '1', 'false', '50', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.record_ai_usage_complete(v_comp_a_id, v_req_inter, 'succeeded', 'gemini', 'gemini-4-hydrogen', 10, 5, 15, NULL, 1, false, 50, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac);
    ASSERT v_log.status = 'succeeded' AND v_log.reserved_tokens = 0;

    -- 3. Expire v_job_id lease -> heartbeat rejected (40001) & job remains recoverable by reaper
    UPDATE public.historical_processing_jobs
    SET lease_expires_at = pg_catalog.now() - interval '5 seconds'
    WHERE id = v_job_id;

    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-heartbeat:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-19-a', '180', '50', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.heartbeat_historical_processing_job(v_job_id, 'worker-19-a', 180, 50, 'Late hb', v_exp_epoch, v_worker_key_id, v_hmac);
    EXCEPTION WHEN SQLSTATE '40001' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Expired worker lease must NOT be renewable through heartbeat.';

    -- Verify reaper recovers expired lease & claims next queued job cleanly
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-19-b', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-19-b', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_cancel_id := ((v_claimed->'job'->>'id'))::uuid;
    ASSERT EXISTS (
        SELECT 1 FROM public.historical_processing_jobs j
        WHERE j.id = v_job_id AND j.status = 'queued' AND j.last_error_code = 'worker_lease_expired'
    ), 'Expired lease must still be recovered cleanly by reaper.';

    -- Cancel v_job_cancel_id -> heartbeat rejected on cancelled job
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM public.cancel_historical_document_job(v_comp_a_id, v_doc_cancel);

    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-heartbeat:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_cancel_id::text), 'worker-19-b', '180', '60', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.heartbeat_historical_processing_job(v_job_cancel_id, 'worker-19-b', 180, 60, 'After cancel', v_exp_epoch, v_worker_key_id, v_hmac);
    EXCEPTION WHEN SQLSTATE '40001' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cancelled job must NOT be renewable through heartbeat.';

    -- Complete extraction on v_doc_review -> test defensive date handling on save_historical_extraction_review
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-19-c', '120', '5', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-19-c', 120, 5, v_exp_epoch, v_worker_key_id, v_hmac);
    v_job_id := ((v_claimed->'job'->>'id'))::uuid;

    v_msg := concat_ws(E'\n', 'wirequote:worker-extract:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), 'worker-19-c', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    PERFORM public.persist_historical_extraction_result(
        v_job_id, 'worker-19-c', 1, false, 'not_needed', 0.90,
        jsonb_build_object('extraction_method', 'deterministic', 'quotation_date_raw', '15-06-2026', 'quotation_date_normalized', '2026-06-15'),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', 'Test item', 'provenance', 'deterministic')),
        v_exp_epoch, v_worker_key_id, v_hmac
    );

    -- Blank & null quotation_date_normalized preserve existing normalized & raw date cleanly
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    SELECT * INTO v_doc_row FROM public.historical_documents WHERE id = v_doc_review;
    v_hb := public.save_historical_extraction_review(
        v_comp_a_id, v_doc_review, v_doc_row.version,
        jsonb_build_object('quotation_date_normalized', '   ', 'quoted_total_normalized', '   '),
        jsonb_build_array(jsonb_build_object('item_category', 'material', 'description', 'Reviewed item', 'is_edited', true))
    );
    SELECT * INTO v_ext_row FROM public.historical_quotation_extractions WHERE document_id = v_doc_review;
    ASSERT v_ext_row.quotation_date_normalized = DATE '2026-06-15'
       AND v_ext_row.quotation_date_raw = '15-06-2026',
        'Blank quotation_date_normalized must preserve existing date and raw provenance.';

    -- Malformed date string rejected with controlled ERRCODE 22023
    v_blocked := false;
    BEGIN
        PERFORM public.save_historical_extraction_review(
            v_comp_a_id, v_doc_review, (v_hb->>'version')::integer,
            jsonb_build_object('quotation_date_normalized', '2026-02-30'),
            '[]'::jsonb
        );
    EXCEPTION WHEN invalid_parameter_value THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Invalid calendar date in save_historical_extraction_review must raise ERRCODE 22023.';

    -- Cross-tenant outsider rejected on review
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_blocked := false;
    BEGIN
        PERFORM public.save_historical_extraction_review(
            v_comp_a_id, v_doc_review, (v_hb->>'version')::integer,
            '{}'::jsonb, '[]'::jsonb
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Outsider review save on Tenant A must fail.';
END $$;

ROLLBACK;
