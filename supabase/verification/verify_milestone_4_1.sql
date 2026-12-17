-- WireQuote Phase 4, Milestone 4.1 Verification Script (Migration 0015)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0015_ai_infrastructure.sql.

-- =============================================================================
-- PART A: Schema, RLS, Key Isolation, Grants & Function Security (Read-Only)
-- =============================================================================

-- A1. Confirm tables exist with RLS enabled (including private.ai_usage_signing_secrets)
SELECT
    n.nspname AS schema_name,
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE (n.nspname = 'public' AND c.relname IN ('company_ai_settings', 'ai_usage_logs'))
   OR (n.nspname = 'private' AND c.relname = 'ai_usage_signing_secrets')
ORDER BY n.nspname, c.relname;

-- A2. Verify authenticated grants: SELECT only on company_ai_settings & ai_usage_logs; ZERO on private secret store
SELECT
    table_schema,
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS granted_privileges
FROM information_schema.role_table_grants
WHERE grantee = 'authenticated'
  AND (
      (table_schema = 'public' AND table_name IN ('company_ai_settings', 'ai_usage_logs'))
      OR (table_schema = 'private' AND table_name = 'ai_usage_signing_secrets')
  )
GROUP BY table_schema, table_name
ORDER BY table_schema, table_name;

-- A3. Verify SECURITY DEFINER AI functions lock search_path = ''
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS config_settings
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE (n.nspname = 'public' AND p.proname IN (
      '_company_ai_billing_window',
      'upsert_company_ai_settings',
      'get_company_ai_usage_summary',
      'record_ai_usage_begin',
      'record_ai_usage_complete'
  ))
   OR (n.nspname = 'private' AND p.proname = '_verify_ai_usage_attestation_hmac')
ORDER BY n.nspname, p.proname;

-- A4. Programmatic assertions (read-only)
DO $$
BEGIN
    ASSERT (
        SELECT COUNT(*) = 3
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE (
            (n.nspname = 'public' AND c.relname IN ('company_ai_settings', 'ai_usage_logs'))
            OR (n.nspname = 'private' AND c.relname = 'ai_usage_signing_secrets')
        ) AND c.relrowsecurity = true
    ), 'company_ai_settings, ai_usage_logs, and private.ai_usage_signing_secrets must all have RLS enabled.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.role_table_grants
        WHERE table_schema = 'public'
          AND grantee IN ('anon', 'authenticated', 'PUBLIC')
          AND table_name IN ('company_ai_settings', 'ai_usage_logs')
          AND privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')
    ), 'Direct write privileges must be revoked on AI settings and usage log tables.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM information_schema.role_table_grants
        WHERE table_schema = 'private'
          AND table_name = 'ai_usage_signing_secrets'
          AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
    ), 'private.ai_usage_signing_secrets must revoke all API grants.';

    ASSERT NOT EXISTS (
        SELECT 1
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE (
            (n.nspname = 'public' AND p.proname IN (
                '_company_ai_billing_window',
                'upsert_company_ai_settings',
                'get_company_ai_usage_summary',
                'record_ai_usage_begin',
                'record_ai_usage_complete'
            ))
            OR (n.nspname = 'private' AND p.proname = '_verify_ai_usage_attestation_hmac')
        )
          AND (p.prosecdef = false OR p.proconfig IS NULL OR NOT ('search_path=' = ANY(p.proconfig) OR 'search_path=""' = ANY(p.proconfig)))
    ), 'All AI SECURITY DEFINER functions must lock search_path.';
END $$;

-- =============================================================================
-- PART B: Transactional Key Isolation, Token Reservation, Retries & RBAC (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_comp_b_id uuid;
    v_cust_a uuid;
    v_q_id uuid;
    v_quote_key_id text := 'verify-0015-quote-only-v1';
    v_quote_secret text := 'verify-0015-quotation-secret-only-32chars!';
    v_ai_key_id text := 'verify-0015-ai-v1';
    v_ai_secret text := 'verify-0015-ai-signing-secret-only-32chars!';
    v_exp_epoch bigint := floor(EXTRACT(EPOCH FROM now()))::bigint + 300;
    v_req_1 uuid := gen_random_uuid();
    v_req_2 uuid := gen_random_uuid();
    v_req_3 uuid := gen_random_uuid();
    v_attempt_id uuid := gen_random_uuid();
    v_begin_msg text;
    v_begin_hmac text;
    v_complete_msg text;
    v_complete_hmac text;
    v_log public.ai_usage_logs;
    v_summary jsonb;
    v_blocked boolean;
    v_cross_count integer;
BEGIN
    -- 1. Seed synthetic auth users & profiles (transactional only)
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner, 'verify41-owner@wirequote.test'),
        (v_estimator, 'verify41-est@wirequote.test'),
        (v_viewer, 'verify41-view@wirequote.test'),
        (v_outsider, 'verify41-out@wirequote.test');

    -- Separate synthetic signing keys per domain
    INSERT INTO private.document_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_quote_key_id, v_quote_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    INSERT INTO private.ai_usage_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_ai_key_id, v_ai_secret, true)
    ON CONFLICT (secret_version) DO UPDATE
    SET secret_value = EXCLUDED.secret_value, is_active = true;

    -- 2. Create Tenant A as v_owner and Tenant B as v_outsider
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 4.1 Tenant A');
    v_comp_a_id := v_comp_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a_id, v_estimator, 'estimator', true),
        (v_comp_a_id, v_viewer, 'viewer', true);

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 4.1 Tenant B');
    v_comp_b_id := v_comp_b.id;

    -- 3. Key isolation checks:
    -- 3a. Quotation signing key CANNOT authorize AI usage RPC
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    v_begin_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-begin:v2', v_quote_key_id,
        lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_1::text),
        'smoke_test', 'gemini', 'gemini-4-hydrogen', '200', '120', v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_quote_secret, v_begin_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_1, 'smoke_test', 'gemini', 'gemini-4-hydrogen', 200, 120, v_exp_epoch, v_quote_key_id, v_begin_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Quotation signing key must NEVER authorize AI usage RPCs.';

    -- 3b. AI signing key CANNOT authorize quotation finalization attempt RPC (0013)
    INSERT INTO public.customers (company_id, customer_type, name, created_by)
    VALUES (v_comp_a_id, 'individual', 'Key Isolation Cust', v_owner)
    RETURNING id INTO v_cust_a;

    v_q_id := (public.save_quotation_draft(
        v_comp_a_id, NULL, NULL,
        jsonb_build_object('customer_id', v_cust_a, 'title', 'Key Isolation Quote', 'quotation_date', '2026-12-17'),
        '[]'::jsonb,
        jsonb_build_array(jsonb_build_object('item_type', 'custom', 'name', 'Switch', 'unit_name', 'Nos', 'quantity', 1, 'unit_price', 100, 'discount_type', 'none', 'discount_value', 0, 'tax_treatment', 'taxable', 'gst_rate', 18, 'sort_order', 0)),
        NULL
    )->>'id')::uuid;

    v_begin_msg := concat_ws(
        E'\n', 'wirequote:attempt:v1', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_q_id::text), '1', lower(v_attempt_id::text),
        format('%s/quotations/%s/final/%s/quotation.pdf', v_comp_a_id, v_q_id, v_attempt_id),
        format('%s/quotations/%s/final/%s/quotation.docx', v_comp_a_id, v_q_id, v_attempt_id),
        v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_ai_secret, v_begin_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.begin_quotation_finalization_attempt(
            v_comp_a_id, v_q_id, 1, v_attempt_id,
            format('%s/quotations/%s/final/%s/quotation.pdf', v_comp_a_id, v_q_id, v_attempt_id),
            format('%s/quotations/%s/final/%s/quotation.docx', v_comp_a_id, v_q_id, v_attempt_id),
            v_exp_epoch, v_ai_key_id, v_begin_hmac
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'AI signing key must NEVER authorize quotation finalization attempt RPCs.';

    -- 4. Configure tight limits: 10 requests/month, 1,000 tokens/month, max 3 concurrent
    PERFORM public.upsert_company_ai_settings(v_comp_a_id, true, 10, 1000, 3);

    -- 5. Reserve 600 tokens on req_1 -> then reserving 500 tokens on req_2 must exceed 1,000 (42901)!
    v_begin_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_1::text),
        'structured_generation', 'gemini', 'gemini-4-hydrogen', '600', '120', v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_ai_secret, v_begin_msg);
    v_log := public.record_ai_usage_begin(v_comp_a_id, v_req_1, 'structured_generation', 'gemini', 'gemini-4-hydrogen', 600, 120, v_exp_epoch, v_ai_key_id, v_begin_hmac);
    ASSERT v_log.status = 'in_progress' AND v_log.reserved_tokens = 600, 'Reservation must record reserved_tokens = 600.';

    v_begin_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_2::text),
        'text_generation', 'gemini', 'gemini-4-hydrogen', '500', '120', v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_ai_secret, v_begin_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_2, 'text_generation', 'gemini', 'gemini-4-hydrogen', 500, 120, v_exp_epoch, v_ai_key_id, v_begin_hmac);
    EXCEPTION WHEN SQLSTATE '42901' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Concurrent token reservation exceeding monthly_token_limit (600 + 500 > 1000) must fail with 42901.';

    -- 6. Complete req_1 consuming only 250 actual tokens across 2 attempts (usage_is_partial = false), releasing 600 reservation
    v_complete_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-complete:v2', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_1::text),
        'succeeded', 'gemini', 'gemini-4-hydrogen',
        '150', '100', '250', '', '2', 'false', '310', '', v_exp_epoch::text
    );
    v_complete_hmac := private._hmac_sha256_hex(v_ai_secret, v_complete_msg);
    v_log := public.record_ai_usage_complete(
        v_comp_a_id, v_req_1, 'succeeded', 'gemini', 'gemini-4-hydrogen',
        150, 100, 250, NULL, 2, false, 310, NULL, v_exp_epoch, v_ai_key_id, v_complete_hmac
    );
    ASSERT v_log.status = 'succeeded' AND v_log.reserved_tokens = 0 AND v_log.attempt_count = 2 AND v_log.total_tokens = 250;

    -- Duplicate completion of req_1 MUST reject with 40001
    v_blocked := false;
    BEGIN
        PERFORM public.record_ai_usage_complete(
            v_comp_a_id, v_req_1, 'succeeded', 'gemini', 'gemini-4-hydrogen',
            150, 100, 250, NULL, 2, false, 310, NULL, v_exp_epoch, v_ai_key_id, v_complete_hmac
        );
    EXCEPTION WHEN SQLSTATE '40001' THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Duplicate completion call on already-settled request_id must be rejected with 40001.';

    -- Now 250 consumed leaves 750 available -> req_2 with 500 reserved tokens succeeds!
    v_begin_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_owner::text), lower(v_req_2::text),
        'text_generation', 'gemini', 'gemini-4-hydrogen', '500', '120', v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_ai_secret, v_begin_msg);
    PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_2, 'text_generation', 'gemini', 'gemini-4-hydrogen', 500, 120, v_exp_epoch, v_ai_key_id, v_begin_hmac);

    -- Check summary reports consumed (250) and active reserved_tokens (500) separately
    v_summary := public.get_company_ai_usage_summary(v_comp_a_id);
    ASSERT (v_summary->'summary'->>'total_tokens')::bigint = 250;
    ASSERT (v_summary->'summary'->>'reserved_tokens')::bigint = 500;

    -- 7. Viewer & cross-tenant isolation assertions
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    v_begin_msg := concat_ws(
        E'\n', 'wirequote:ai-usage-begin:v2', v_ai_key_id,
        lower(v_comp_a_id::text), lower(v_viewer::text), lower(v_req_3::text),
        'smoke_test', 'gemini', 'gemini-4-hydrogen', '100', '120', v_exp_epoch::text
    );
    v_begin_hmac := private._hmac_sha256_hex(v_ai_secret, v_begin_msg);
    v_blocked := false;
    BEGIN
        PERFORM public.record_ai_usage_begin(v_comp_a_id, v_req_3, 'smoke_test', 'gemini', 'gemini-4-hydrogen', 100, 120, v_exp_epoch, v_ai_key_id, v_begin_hmac);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Viewer must be blocked from invoking AI usage.';

    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    SET LOCAL ROLE authenticated;
    SELECT COUNT(*) INTO v_cross_count FROM public.ai_usage_logs WHERE company_id = v_comp_a_id;
    ASSERT v_cross_count = 0, 'Cross-tenant RLS must hide Tenant A AI usage logs from Tenant B.';
    RESET ROLE;
END $$;

ROLLBACK;
