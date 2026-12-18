-- WireQuote Phase 4, Milestone 4.2 Compatibility Fix Verification (Migration 0017)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0017_historical_worker_ai_usage_completion_fix.sql.

-- =============================================================================
-- PART A: Function Definition, Grants, Security & NOT NULL Constraint Checks
-- =============================================================================

-- A1. Inspect worker_record_ai_usage_complete configuration and ai_usage_logs.lease_expires_at
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS signature,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'worker_record_ai_usage_complete';

-- A2. Programmatic assertions (read-only)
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
      AND p.proname = 'worker_record_ai_usage_complete';

    ASSERT v_oid IS NOT NULL, 'public.worker_record_ai_usage_complete must exist.';

    ASSERT EXISTS (
        SELECT 1
        FROM pg_proc p
        WHERE p.oid = v_oid
          AND p.prosecdef = true
          AND p.proconfig IS NOT NULL
          AND ('search_path=' = ANY(p.proconfig) OR 'search_path=""' = ANY(p.proconfig))
    ), 'worker_record_ai_usage_complete must be SECURITY DEFINER with locked search_path.';

    ASSERT pg_catalog.strpos(v_src, 'lease_expires_at = NULL') = 0,
        'worker_record_ai_usage_complete must NOT set ai_usage_logs.lease_expires_at = NULL.';

    ASSERT pg_catalog.strpos(v_src, 'j.lease_expires_at >') > 0
       AND pg_catalog.strpos(v_src, 'j.status = ''processing''') > 0,
        'worker_record_ai_usage_complete must require an active unexpired worker job lease.';

    ASSERT EXISTS (
        SELECT 1
        FROM pg_attribute a
        WHERE a.attrelid = 'public.ai_usage_logs'::regclass
          AND a.attname = 'lease_expires_at'
          AND a.attnotnull = true
    ), 'public.ai_usage_logs.lease_expires_at NOT NULL constraint must remain preserved.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name = 'worker_record_ai_usage_complete'
          AND grantee IN ('PUBLIC', 'anon')
    ), 'PUBLIC and anon must NOT have EXECUTE privilege on worker_record_ai_usage_complete.';

    ASSERT EXISTS (
        SELECT 1
        FROM information_schema.routine_privileges
        WHERE specific_schema = 'public'
          AND routine_name = 'worker_record_ai_usage_complete'
          AND grantee = 'authenticated'
          AND privilege_type = 'EXECUTE'
    ), 'authenticated role must have EXECUTE privilege on worker_record_ai_usage_complete.';
END $$;

-- =============================================================================
-- PART B: Transactional Worker & Interactive AI Accounting Verification (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_worker uuid := gen_random_uuid();
    v_other_worker uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_comp_b_id uuid;
    v_doc_a uuid := gen_random_uuid();
    v_created jsonb;
    v_claimed jsonb;
    v_job_id uuid;
    v_worker_key_id text := 'verify-0017-worker-v1';
    v_worker_secret text := 'verify-0017-worker-signing-secret-32chars!';
    v_ai_key_id text := 'verify-0017-ai-v1';
    v_ai_secret text := 'verify-0017-ai-signing-secret-only-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_req_ok uuid := gen_random_uuid();
    v_req_fail uuid := gen_random_uuid();
    v_req_conc uuid := gen_random_uuid();
    v_req_quota uuid := gen_random_uuid();
    v_req_interactive uuid := gen_random_uuid();
    v_log public.ai_usage_logs;
    v_summary jsonb;
    v_blocked boolean;
    v_cross_count integer;
    v_msg text;
    v_hmac text;
    v_ai_msg text;
    v_ai_hmac text;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify17-owner@wirequote.test'),
        (v_outsider, 'verify17-out@wirequote.test'),
        (v_worker, 'verify17-worker@wirequote.test'),
        (v_other_worker, 'verify17-worker2@wirequote.test');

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
    v_comp_a := public.create_company_with_owner('Verify 0017 Tenant A');
    v_comp_a_id := v_comp_a.id;

    -- Configure strict token & concurrency limits to test slot & reservation release
    PERFORM public.upsert_company_ai_settings(v_comp_a_id, true, 50, 500, 1);

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 0017 Tenant B');
    v_comp_b_id := v_comp_b.id;

    -- Create Tenant A document with external AI authorized & claim via dedicated worker
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_created := public.create_historical_document_with_job(
        v_comp_a_id, v_doc_a, 'Verify 0017 Worker AI Doc', 'boq.pdf', 'boq.pdf', 'pdf',
        'application/pdf', 2048, repeat('b', 64),
        format('%s/historical/%s/original.pdf', v_comp_a_id, v_doc_a),
        '2026-06-15', 'WQ-0017-01', true
    );
    v_job_id := ((v_created->'job'->>'id'))::uuid;

    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-claim:v1', v_worker_key_id, lower(v_worker::text), 'worker-verify-17', '120', '2', v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_claimed := public.claim_historical_processing_job('worker-verify-17', 120, 2, v_exp_epoch, v_worker_key_id, v_hmac);
    ASSERT (v_claimed->'job'->>'id')::uuid = v_job_id, 'Worker claim must lock Tenant A job.';

    -- 1. Begin & test concurrent limit = 1 while in_progress
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_ok::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_ok::text), 'structured_generation', 'gemini', 'gemini-4-hydrogen', '350', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.worker_record_ai_usage_begin(v_job_id, v_req_ok, 'structured_generation', 'gemini', 'gemini-4-hydrogen', 350, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    ASSERT v_log.lease_expires_at IS NOT NULL AND v_log.reserved_tokens = 350;

    -- Concurrent request while 1 slot active must be blocked (42901)
    v_blocked := false;
    BEGIN
        v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_conc::text), v_exp_epoch::text);
        v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
        v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_conc::text), 'embedding', 'gemini', 'gemini-embedding-001', '50', '90', v_exp_epoch::text);
        v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
        PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_conc, 'embedding', 'gemini', 'gemini-embedding-001', 50, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN SQLSTATE '42901' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Active in_progress worker AI request must hold concurrency slot.';

    -- 2. Successful worker completion preserves non-null lease_expires_at & releases tokens/slot
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_ok::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_ok::text), 'succeeded', 'gemini', 'gemini-4-hydrogen', '100', '50', '150', '0.000125', '1', 'false', '450', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.worker_record_ai_usage_complete(v_job_id, v_req_ok, 'succeeded', 'gemini', 'gemini-4-hydrogen', 100, 50, 150, 0.000125, 1, false, 450, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    ASSERT v_log.status = 'succeeded'
       AND v_log.reserved_tokens = 0
       AND v_log.lease_expires_at IS NOT NULL
       AND v_log.completed_at IS NOT NULL,
        'Successful completion must preserve non-null lease_expires_at and release reserved_tokens.';

    -- 3. Duplicate completion rejected cleanly (SQLSTATE 40001)
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req_ok, 'succeeded', 'gemini', 'gemini-4-hydrogen', 100, 50, 150, 0.000125, 1, false, 450, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN SQLSTATE '40001' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Duplicate worker AI completion must fail with serialization error 40001.';

    -- 4. Failed worker completion also preserves non-null lease_expires_at & releases tokens/slot
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_fail::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_fail::text), 'embedding', 'gemini', 'gemini-embedding-001', '300', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_fail, 'embedding', 'gemini', 'gemini-embedding-001', 300, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);

    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_fail::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_fail::text), 'failed', 'gemini', 'gemini-embedding-001', '', '', '', '', '1', 'true', '200', 'rate_limit', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.worker_record_ai_usage_complete(v_job_id, v_req_fail, 'failed', 'gemini', 'gemini-embedding-001', NULL, NULL, NULL, NULL, 1, true, 200, 'rate_limit', v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    ASSERT v_log.status = 'failed'
       AND v_log.reserved_tokens = 0
       AND v_log.lease_expires_at IS NOT NULL
       AND v_log.error_category = 'rate_limit',
        'Failed worker completion must preserve lease_expires_at and release reserved tokens.';

    -- 5. Confirm 350 reserved tokens + slot were released (committed=150 + new 300 = 450 <= 500)
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_summary := public.get_company_ai_usage_summary(v_comp_a_id);
    ASSERT (v_summary->'summary'->>'active_concurrent_requests')::integer = 0
       AND (v_summary->'summary'->>'reserved_tokens')::bigint = 0
       AND (v_summary->'summary'->>'total_tokens')::bigint = 150,
        'Summary must reflect 0 active concurrent requests, 0 reserved tokens, and 150 committed tokens.';

    -- Interactive AI flow (Milestone 4.1) remains compatible & releases quota cleanly
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_interactive::text), 'smoke_test', 'gemini', 'gemini-4-hydrogen', '200', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_interactive, 'smoke_test', 'gemini', 'gemini-4-hydrogen', 200, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac);

    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_interactive::text), 'succeeded', 'gemini', 'gemini-4-hydrogen', '40', '20', '60', '', '1', 'false', '120', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_log := public.record_ai_usage_complete(v_comp_a_id, v_req_interactive, 'succeeded', 'gemini', 'gemini-4-hydrogen', 40, 20, 60, NULL, 1, false, 120, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac);
    ASSERT v_log.status = 'succeeded' AND v_log.lease_expires_at IS NOT NULL;

    -- 6. Prepare a new in_progress reservation to test unauthorized worker, cross-tenant, and expired lease rejection
    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-begin:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_quota::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_quota::text), 'embedding', 'gemini', 'gemini-embedding-001', '50', '90', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    PERFORM public.worker_record_ai_usage_begin(v_job_id, v_req_quota, 'embedding', 'gemini', 'gemini-embedding-001', 50, 90, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);

    -- Wrong worker UID rejected
    PERFORM set_config('request.jwt.claim.sub', v_other_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_other_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_quota::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_ai_msg := concat_ws(E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id, lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_quota::text), 'succeeded', 'gemini', 'gemini-embedding-001', '20', '0', '20', '', '1', 'false', '80', '', v_exp_epoch::text);
    v_ai_hmac := private._hmac_sha256_hex(v_ai_secret, v_ai_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req_quota, 'succeeded', 'gemini', 'gemini-embedding-001', 20, 0, 20, NULL, 1, false, 80, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Non-claiming worker must NOT settle another worker job AI reservation.';

    -- Cross-tenant outsider rejected & RLS SELECT sees 0 Tenant A rows
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    SET LOCAL ROLE authenticated;
    SELECT COUNT(*) INTO v_cross_count FROM public.ai_usage_logs WHERE company_id = v_comp_a_id;
    ASSERT v_cross_count = 0, 'Cross-tenant user must see 0 rows in Tenant A ai_usage_logs.';
    RESET ROLE;

    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req_quota, 'succeeded', 'gemini', 'gemini-embedding-001', 20, 0, 20, NULL, 1, false, 80, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-tenant user must NOT invoke worker AI completion on Tenant A job.';

    -- Expired worker job lease rejected
    UPDATE public.historical_processing_jobs
    SET lease_expires_at = pg_catalog.now() - interval '5 seconds'
    WHERE id = v_job_id;

    PERFORM set_config('request.jwt.claim.sub', v_worker::text, true);
    v_msg := concat_ws(E'\n', 'wirequote:worker-ai-complete:v1', v_worker_key_id, lower(v_worker::text), lower(v_job_id::text), lower(v_comp_a_id::text), lower(v_req_quota::text), v_exp_epoch::text);
    v_hmac := private._hmac_sha256_hex(v_worker_secret, v_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.worker_record_ai_usage_complete(v_job_id, v_req_quota, 'succeeded', 'gemini', 'gemini-embedding-001', 20, 0, 20, NULL, 1, false, 80, NULL, v_exp_epoch, v_ai_key_id, v_ai_hmac, v_worker_key_id, v_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Expired worker job lease must fail worker_record_ai_usage_complete cleanly.';
END $$;

ROLLBACK;
