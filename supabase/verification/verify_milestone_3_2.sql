-- WireQuote Milestone 3.2 Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe isolation & RBAC checks)
-- in the Supabase Dashboard SQL Editor after applying 0005_materials_catalogue.sql.

-- =============================================================================
-- PART A: Schema, Composite FKs, Grants, Triggers & Policies (Read-Only)
-- =============================================================================

-- A1. Verify tables exist and RLS is enabled
SELECT
    tablename,
    rowsecurity AS rls_enabled
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN ('material_categories', 'material_units', 'materials', 'material_costs')
ORDER BY tablename;

-- A2. Verify materials table does NOT store purchase_price and uses numeric prices
SELECT
    table_name,
    column_name,
    data_type,
    numeric_precision,
    numeric_scale
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN ('materials', 'material_costs')
  AND column_name IN ('purchase_price', 'selling_price', 'gst_rate')
ORDER BY table_name, column_name;

-- A3. Verify same-company composite foreign keys exist on materials & material_costs
SELECT
    conrelid::regclass::text AS table_name,
    conname,
    pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid IN ('public.materials'::regclass, 'public.material_costs'::regclass)
  AND contype = 'f'
ORDER BY table_name, conname;

-- A4. Verify authenticated grants (SELECT, INSERT, UPDATE only; NO DELETE; anon/PUBLIC excluded)
SELECT
    grantee,
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN ('material_categories', 'material_units', 'materials', 'material_costs')
  AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
GROUP BY grantee, table_name
ORDER BY table_name, grantee;

-- A5. Verify SECURITY DEFINER search_path locks and triggers
SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'can_edit_company_materials',
      'guard_material_metadata_changes',
      'guard_material_cost_changes',
      'seed_default_material_catalog_metadata',
      'import_materials_batch'
  )
ORDER BY p.proname;

-- A6. Verify RLS policies across all 4 tables
SELECT
    tablename,
    policyname,
    cmd,
    roles
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('material_categories', 'material_units', 'materials', 'material_costs')
ORDER BY tablename, cmd, policyname;

-- =============================================================================
-- PART B: Transactional Isolation, Cost Confidentiality, Composite FK & RBAC Tests
-- (Runs inside BEGIN ... ROLLBACK so zero test rows persist)
-- =============================================================================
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
    v_comp_a uuid;
    v_comp_b uuid;
    v_cat_a uuid;
    v_cat_b uuid;
    v_unit_a uuid;
    v_mat_a uuid;
    v_visible_count integer;
    v_rows integer;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm32-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_admin, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm32-admin@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm32-estimator@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm32-viewer@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm32-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Company A and its initial owner via the authorized onboarding RPC
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a
    FROM public.create_company_with_owner('Verify M32 Co A');
    v_comp_a := v_company_a.id;

    -- Assign non-owner roles for Company A as authenticated owner
    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a, v_admin, 'admin', true),
        (v_comp_a, v_estimator, 'estimator', true),
        (v_comp_a, v_viewer, 'viewer', true);

    INSERT INTO public.material_categories (company_id, name, created_by)
    VALUES (v_comp_a, 'Switchgear', v_owner)
    RETURNING id INTO v_cat_a;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES (v_comp_a, 'Piece', 'pcs', v_owner)
    RETURNING id INTO v_unit_a;

    INSERT INTO public.materials (
        company_id, category_id, unit_id, name, material_code, selling_price, gst_rate, created_by
    )
    VALUES (
        v_comp_a, v_cat_a, v_unit_a, 'MCB 32A SP', 'MCB-32-SP', 245.50, 18.00, v_owner
    )
    RETURNING id INTO v_mat_a;

    INSERT INTO public.material_costs (material_id, company_id, purchase_price, updated_by)
    VALUES (v_mat_a, v_comp_a, 182.25, v_owner);

    -- Create Company B and its initial owner via the authorized onboarding RPC
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b
    FROM public.create_company_with_owner('Verify M32 Co B');
    v_comp_b := v_company_b.id;

    INSERT INTO public.material_categories (company_id, name, created_by)
    VALUES (v_comp_b, 'Other Co Category', v_outsider)
    RETURNING id INTO v_cat_b;

    -- 1. Cross-company composite FK MUST reject referencing Co B's category inside Co A
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        INSERT INTO public.materials (company_id, category_id, name, created_by)
        VALUES (v_comp_a, v_cat_b, 'Bad FK Material', v_owner);
    EXCEPTION
        WHEN foreign_key_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: cross-company category FK violation did not occur';
    END IF;

    -- 2. Estimator: can view & edit permitted fields, CANNOT read/write purchase_price or archive
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.materials WHERE id = v_mat_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Estimator should view company material';
    END IF;

    UPDATE public.materials SET specifications = '32A 10kA C-Curve' WHERE id = v_mat_a;

    SELECT count(*) INTO v_visible_count FROM public.material_costs WHERE material_id = v_mat_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator read purchase cost rows';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.material_costs (material_id, company_id, purchase_price, updated_by)
        VALUES (v_mat_a, v_comp_a, 100.00, v_estimator);
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator wrote purchase cost row';
    END IF;

    v_blocked := false;
    BEGIN
        UPDATE public.materials SET is_active = false WHERE id = v_mat_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator archived material via direct UPDATE';
    END IF;

    v_blocked := false;
    BEGIN
        UPDATE public.materials SET company_id = v_comp_b WHERE id = v_mat_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: company_id modification succeeded';
    END IF;

    -- 3. Viewer: strictly read-only on materials, zero access to costs
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.materials WHERE id = v_mat_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Viewer should read company material';
    END IF;

    SELECT count(*) INTO v_visible_count FROM public.material_costs WHERE material_id = v_mat_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Viewer read purchase cost rows';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.materials (company_id, name, created_by)
        VALUES (v_comp_a, 'Blocked By Viewer', v_viewer);
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Viewer inserted material';
    END IF;

    -- 4. Admin: can read/update purchase cost and archive/restore; permanent DELETE still blocked
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_admin::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_admin::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.material_costs WHERE material_id = v_mat_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Admin should read company purchase cost row';
    END IF;

    UPDATE public.material_costs SET purchase_price = 185.00, updated_by = v_admin WHERE material_id = v_mat_a;
    UPDATE public.materials SET is_active = false WHERE id = v_mat_a;
    UPDATE public.materials SET is_active = true WHERE id = v_mat_a;

    v_blocked := false;
    BEGIN
        DELETE FROM public.materials WHERE id = v_mat_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Permanent DELETE succeeded on materials';
    END IF;

    -- 5. Cross-tenant outsider sees 0 rows and updates 0 rows on Company A
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.materials WHERE id = v_mat_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider read Company A material';
    END IF;

    UPDATE public.materials SET name = 'Tampered' WHERE id = v_mat_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider updated Company A material';
    END IF;

    -- 6. Anonymous role has zero access
    RESET ROLE;
    SET LOCAL ROLE anon;
    v_blocked := false;
    BEGIN
        PERFORM 1 FROM public.materials LIMIT 1;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: anon role accessed public.materials';
    END IF;

    RESET ROLE;
    RAISE NOTICE 'Milestone 3.2 verification PASSED: materials schema, composite FKs, cost confidentiality, grants, RLS, RBAC, and tenant isolation confirmed.';
END $$;

ROLLBACK;
