-- Milestone 2.2 — Verification Queries & Non-Destructive Tenant Isolation Tests
-- Run these sections in the Supabase Dashboard SQL Editor after applying migrations 0001, 0002, and 0003.

-- ============================================================================
-- PART A: Schema, RLS, Grants, Security Definer & Storage Checks (Read-Only)
-- ============================================================================

-- A1. Verify tables exist and Row Level Security is enabled
SELECT
    schemaname,
    tablename,
    rowsecurity AS rls_enabled
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN ('profiles', 'companies', 'company_members')
ORDER BY tablename;

-- A2. Verify indexes exist on foreign keys and tenant lookup columns
SELECT
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('profiles', 'companies', 'company_members')
ORDER BY tablename, indexname;

-- A3. Verify explicit table grants (anon and public must NOT appear; authenticated has scoped privileges)
SELECT
    grantee,
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN ('profiles', 'companies', 'company_members')
  AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
GROUP BY grantee, table_name
ORDER BY table_name, grantee;

-- A4. Verify SECURITY DEFINER functions have fixed search_path = ''
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'handle_new_user',
      'set_updated_at',
      'is_company_member',
      'is_company_admin',
      'is_company_owner',
      'guard_company_immutable_fields',
      'guard_company_member_changes',
      'create_company_with_owner'
  )
ORDER BY p.proname;

-- A5. Verify private storage bucket and storage.objects policies
SELECT
    id,
    name,
    public,
    file_size_limit,
    allowed_mime_types
FROM storage.buckets
WHERE id = 'company-assets';

SELECT
    policyname,
    cmd,
    roles
FROM pg_policies
WHERE schemaname = 'storage'
  AND tablename = 'objects'
  AND policyname LIKE 'company_assets_%'
ORDER BY policyname;

-- ============================================================================
-- PART B: Transactional Tenant Isolation & Privilege Escalation Test
-- Wrapped in BEGIN ... ROLLBACK so ZERO test data persists in the database.
-- ============================================================================

BEGIN;

DO $$
DECLARE
    v_user_a uuid := gen_random_uuid();
    v_user_b uuid := gen_random_uuid();
    v_company_a public.companies;
    v_company_b public.companies;
    v_count integer;
    v_rows integer;
    v_blocked boolean;
BEGIN
    -- 1. Create two synthetic auth users
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (
            v_user_a,
            '00000000-0000-0000-0000-000000000000',
            'authenticated',
            'authenticated',
            'tenant-a-test@example.com',
            'not-a-real-hash',
            timezone('utc', now()),
            '{"provider":"email","providers":["email"]}'::jsonb,
            '{"full_name":"Tester Alpha"}'::jsonb,
            timezone('utc', now()),
            timezone('utc', now())
        ),
        (
            v_user_b,
            '00000000-0000-0000-0000-000000000000',
            'authenticated',
            'authenticated',
            'tenant-b-test@example.com',
            'not-a-real-hash',
            timezone('utc', now()),
            '{"provider":"email","providers":["email"]}'::jsonb,
            '{"full_name":"Tester Beta"}'::jsonb,
            timezone('utc', now()),
            timezone('utc', now())
        );

    -- 2. Verify automatic profile creation trigger
    SELECT count(*) INTO v_count
    FROM public.profiles
    WHERE id IN (v_user_a, v_user_b);
    IF v_count <> 2 THEN
        RAISE EXCEPTION 'Expected 2 auto-created profiles, got %', v_count;
    END IF;

    -- 3. Act as authenticated User A and onboard Company A
    PERFORM set_config('request.jwt.claim.sub', v_user_a::text, true);
    PERFORM set_config(
        'request.jwt.claims',
        json_build_object('sub', v_user_a::text, 'role', 'authenticated')::text,
        true
    );
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a
    FROM public.create_company_with_owner('Test Electrical A', 'a@example.com');

    IF v_company_a.id IS NULL THEN
        RAISE EXCEPTION 'Company A creation failed';
    END IF;

    SELECT count(*) INTO v_count
    FROM public.company_members
    WHERE company_id = v_company_a.id AND user_id = v_user_a AND role = 'owner';
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'Expected User A to be owner of Company A';
    END IF;

    -- 4. Act as authenticated User B and onboard Company B
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_user_b::text, true);
    PERFORM set_config(
        'request.jwt.claims',
        json_build_object('sub', v_user_b::text, 'role', 'authenticated')::text,
        true
    );
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b
    FROM public.create_company_with_owner('Test Electrical B', 'b@example.com');

    -- 5. Cross-tenant isolation checks (User B cannot read or update Company A or User A profile)
    SELECT count(*) INTO v_count FROM public.companies WHERE id = v_company_a.id;
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: User B could see Company A';
    END IF;

    UPDATE public.companies SET name = 'Tampered Name' WHERE id = v_company_a.id;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: User B updated Company A';
    END IF;

    SELECT count(*) INTO v_count FROM public.profiles WHERE id = v_user_a;
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: User B could read User A profile';
    END IF;

    -- 6. Direct company INSERT without RPC must be blocked
    v_blocked := false;
    BEGIN
        INSERT INTO public.companies (name, created_by)
        VALUES ('Unauthorized Direct Co', v_user_b);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Direct INSERT into public.companies succeeded';
    END IF;

    -- 7. Cross-company membership insertion must be blocked
    v_blocked := false;
    BEGIN
        INSERT INTO public.company_members (company_id, user_id, role)
        VALUES (v_company_a.id, v_user_b, 'owner');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: User B inserted membership into Company A';
    END IF;

    -- 8. Last owner demotion/deactivation on Company B must be blocked
    v_blocked := false;
    BEGIN
        UPDATE public.company_members
        SET role = 'admin'
        WHERE company_id = v_company_b.id AND user_id = v_user_b;
    EXCEPTION WHEN check_violation THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Last owner demotion was allowed';
    END IF;

    -- 9. Storage isolation test (User A inserts Company A logo; User B is blocked from inserting & reading)
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_user_a::text, true);
    PERFORM set_config(
        'request.jwt.claims',
        json_build_object('sub', v_user_a::text, 'role', 'authenticated')::text,
        true
    );
    SET LOCAL ROLE authenticated;

    INSERT INTO storage.objects (bucket_id, name, owner)
    VALUES ('company-assets', v_company_a.id::text || '/logo/logo.png', v_user_a);

    SELECT count(*) INTO v_count
    FROM storage.objects
    WHERE bucket_id = 'company-assets'
      AND name = v_company_a.id::text || '/logo/logo.png';
    IF v_count <> 1 THEN
        RAISE EXCEPTION 'STORAGE FAILURE: User A could not access own Company A logo';
    END IF;

    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_user_b::text, true);
    PERFORM set_config(
        'request.jwt.claims',
        json_build_object('sub', v_user_b::text, 'role', 'authenticated')::text,
        true
    );
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_count
    FROM storage.objects
    WHERE bucket_id = 'company-assets'
      AND name = v_company_a.id::text || '/logo/logo.png';
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'STORAGE ISOLATION FAILURE: User B accessed Company A logo';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO storage.objects (bucket_id, name, owner)
        VALUES ('company-assets', v_company_a.id::text || '/logo/intruder.png', v_user_b);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'STORAGE ISOLATION FAILURE: User B uploaded into Company A bucket path';
    END IF;

    -- 10. Anonymous role must have zero access to tenant tables
    RESET ROLE;
    SET LOCAL ROLE anon;
    v_blocked := false;
    BEGIN
        PERFORM 1 FROM public.companies LIMIT 1;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: anon role accessed public.companies';
    END IF;

    RESET ROLE;
    RAISE NOTICE 'Milestone 2.2 verification PASSED: profiles, RLS, grants, RPC, role guards, and storage isolation confirmed.';
END;
$$;

ROLLBACK;
