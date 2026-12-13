-- Milestone 3.1 — Customer Management Verification & Rolled-Back Isolation Script
-- Run in Supabase Dashboard SQL Editor after applying migration 0004_customers.sql.

-- ============================================================================
-- PART A: Read-Only Schema, Grants, RLS & Security Definer Verification
-- ============================================================================

-- A1. Verify customers table exists with RLS enabled
SELECT
    schemaname,
    tablename,
    rowsecurity AS rls_enabled
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename = 'customers';

-- A2. Verify indexes on customers
SELECT
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'customers'
ORDER BY indexname;

-- A3. Verify explicit grants (anon/PUBLIC excluded; authenticated has SELECT, INSERT, UPDATE only — NO DELETE)
SELECT
    grantee,
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name = 'customers'
  AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
GROUP BY grantee, table_name
ORDER BY grantee;

-- A4. Verify SECURITY DEFINER functions have fixed search_path = ''
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN ('can_edit_company_customers', 'guard_customer_changes')
ORDER BY p.proname;

-- A5. Verify RLS policies on public.customers
SELECT
    policyname,
    cmd,
    roles
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'customers'
ORDER BY policyname;

-- ============================================================================
-- PART B: Rolled-Back Multi-Tenant, RBAC & Safeguard Verification
-- Wrapped in BEGIN ... ROLLBACK so zero test data persists.
-- ============================================================================

BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_admin uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_company_a public.companies;
    v_company_b public.companies;
    v_customer_id uuid;
    v_count integer;
    v_rows integer;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm31-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_admin, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm31-admin@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm31-estimator@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm31-viewer@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm31-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Company A (owner) and Company B (outsider)
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;
    SELECT * INTO v_company_a FROM public.create_company_with_owner('M31 Company A');

    INSERT INTO public.company_members (company_id, user_id, role)
    VALUES
        (v_company_a.id, v_admin, 'admin'),
        (v_company_a.id, v_estimator, 'estimator'),
        (v_company_a.id, v_viewer, 'viewer');

    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;
    SELECT * INTO v_company_b FROM public.create_company_with_owner('M31 Company B');

    -- Estimator can create & edit customer, but CANNOT archive or change company_id/created_by
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    INSERT INTO public.customers (company_id, customer_type, name, created_by)
    VALUES (v_company_a.id, 'business', 'Sparkline Builders', v_estimator)
    RETURNING id INTO v_customer_id;

    UPDATE public.customers SET phone = '+91 98000 00001' WHERE id = v_customer_id;

    v_blocked := false;
    BEGIN
        UPDATE public.customers SET is_active = false WHERE id = v_customer_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator archived customer via direct UPDATE';
    END IF;

    v_blocked := false;
    BEGIN
        UPDATE public.customers SET company_id = v_company_b.id WHERE id = v_customer_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: company_id modification succeeded';
    END IF;

    -- Viewer is read-only (SELECT succeeds; INSERT/UPDATE blocked)
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_count FROM public.customers WHERE id = v_customer_id;
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Viewer could not read company customer';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.customers (company_id, name, created_by)
        VALUES (v_company_a.id, 'Blocked By Viewer', v_viewer);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Viewer inserted customer';
    END IF;

    -- Admin can archive and restore; permanent DELETE is blocked even for owner/admin
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_admin::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_admin::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    UPDATE public.customers SET is_active = false WHERE id = v_customer_id;
    UPDATE public.customers SET is_active = true WHERE id = v_customer_id;

    v_blocked := false;
    BEGIN
        DELETE FROM public.customers WHERE id = v_customer_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Permanent DELETE succeeded on customers';
    END IF;

    -- Outsider (Tenant B) sees 0 rows and updates 0 rows on Company A
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_count FROM public.customers WHERE id = v_customer_id;
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider read Company A customer';
    END IF;

    UPDATE public.customers SET name = 'Tampered' WHERE id = v_customer_id;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider updated Company A customer';
    END IF;

    -- Anonymous role has zero access
    RESET ROLE;
    SET LOCAL ROLE anon;
    v_blocked := false;
    BEGIN
        PERFORM 1 FROM public.customers LIMIT 1;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: anon role accessed public.customers';
    END IF;

    RESET ROLE;
    RAISE NOTICE 'Milestone 3.1 verification PASSED: customers schema, grants, RLS, RBAC, immutability, and tenant isolation confirmed.';
END;
$$;

ROLLBACK;
