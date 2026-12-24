-- ============================================================================
-- Verification Script for 0024_rate_suggestions_feedback.sql
-- Run Part A (read-only) first, then Part B (transactional ROLLBACK).
-- ============================================================================

-- ========================= PART A: READ-ONLY CHECKS =========================

-- A1. Confirm both tables exist with RLS enabled
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('company_rate_settings', 'rate_suggestion_feedback')
ORDER BY c.relname;

-- A2. Confirm authenticated holds SELECT only (zero direct INSERT/UPDATE/DELETE)
SELECT
    table_name,
    grantee,
    privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN ('company_rate_settings', 'rate_suggestion_feedback')
  AND grantee IN ('anon', 'authenticated')
ORDER BY table_name, grantee, privilege_type;

-- A3. Confirm SECURITY DEFINER functions lock search_path = ''
SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS config_settings
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN ('upsert_company_rate_settings', 'record_rate_suggestion_feedback')
ORDER BY p.proname;


-- ================= PART B: TRANSACTIONAL SECURITY TESTS =====================
BEGIN;

DO $$
DECLARE
    v_owner uuid := '99240000-0000-4000-8000-000000000001';
    v_est uuid := '99240000-0000-4000-8000-000000000002';
    v_viewer uuid := '99240000-0000-4000-8000-000000000003';
    v_outsider uuid := '99240000-0000-4000-8000-000000000004';
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_settings public.company_rate_settings;
    v_fb_id uuid;
BEGIN
    INSERT INTO auth.users (id, email, raw_user_meta_data)
    VALUES
        (v_owner, 'v0024-owner@wirequote.test', '{}'::jsonb),
        (v_est, 'v0024-est@wirequote.test', '{}'::jsonb),
        (v_viewer, 'v0024-viewer@wirequote.test', '{}'::jsonb),
        (v_outsider, 'v0024-out@wirequote.test', '{}'::jsonb);

    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a := public.create_company_with_owner('Verify 0024 Co A', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'V24A-', NULL);

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a.id, v_est, 'estimator', true),
        (v_comp_a.id, v_viewer, 'viewer', true);

    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_outsider::text, true);
    v_comp_b := public.create_company_with_owner('Verify 0024 Co B', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'V24B-', NULL);

    -- 1. Owner can upsert confidential target margin settings
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_owner::text, true);
    v_settings := public.upsert_company_rate_settings(v_comp_a.id, 22.50, 180);
    IF v_settings.target_gross_margin_pct <> 22.50 OR v_settings.stale_evidence_days <> 180 THEN
        RAISE EXCEPTION 'Unexpected company_rate_settings values';
    END IF;

    -- 2. Estimator CANNOT update confidential rate settings (42501)
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_est::text, true);
    BEGIN
        PERFORM public.upsert_company_rate_settings(v_comp_a.id, 30.00, 180);
        RAISE EXCEPTION 'Expected estimator update rejection on rate settings';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 3. Estimator CAN record own feedback
    v_fb_id := public.record_rate_suggestion_feedback(
        v_comp_a.id, NULL, 'material', NULL, 'accepted', 450.00, 450.00, 'INR', 'high', 5
    );
    IF v_fb_id IS NULL THEN
        RAISE EXCEPTION 'Expected non-null feedback id';
    END IF;

    -- 4. Viewer CANNOT record feedback (42501)
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_viewer::text, true);
    BEGIN
        PERFORM public.record_rate_suggestion_feedback(
            v_comp_a.id, NULL, 'material', NULL, 'dismissed', 450.00, NULL, 'INR', 'medium', 2
        );
        RAISE EXCEPTION 'Expected viewer feedback rejection';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 5. Cross-company outsider CANNOT record feedback into Company A (42501)
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_outsider::text, true);
    BEGIN
        PERFORM public.record_rate_suggestion_feedback(
            v_comp_a.id, NULL, 'material', NULL, 'manual', NULL, 500.00, 'INR', 'insufficient_evidence', 0
        );
        RAISE EXCEPTION 'Expected cross-company feedback rejection';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    RAISE NOTICE 'VERIFY_0024_PART_B_PASSED';
END $$;

ROLLBACK;
