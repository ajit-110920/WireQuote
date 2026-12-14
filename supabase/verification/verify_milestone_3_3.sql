-- WireQuote Milestone 3.3 Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe isolation, duplicate & RBAC checks)
-- in the Supabase Dashboard SQL Editor after applying 0006_services_catalogue.sql.

-- =============================================================================
-- PART A: Schema, Composite FKs, Unique Indexes, Grants, Triggers & Policies
-- =============================================================================

-- A1. Verify tables exist and RLS is enabled
SELECT
    tablename,
    rowsecurity AS rls_enabled
FROM pg_tables
WHERE schemaname = 'public'
  AND tablename IN ('service_categories', 'services', 'service_costs')
ORDER BY tablename;

-- A2. Verify services table does NOT store cost_price and uses numeric monetary/tax types
SELECT
    table_name,
    column_name,
    data_type,
    numeric_precision,
    numeric_scale
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN ('services', 'service_costs')
  AND column_name IN ('cost_price', 'selling_price', 'gst_rate')
ORDER BY table_name, column_name;

-- A3. Verify same-company composite FKs (including shared material_units) exist on services & service_costs
SELECT
    conrelid::regclass::text AS table_name,
    conname,
    pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE conrelid IN ('public.services'::regclass, 'public.service_costs'::regclass)
  AND contype = 'f'
ORDER BY table_name, conname;

-- A4. Verify unique indexes enforce company-scoped service_code and service name uniqueness
SELECT
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('service_categories', 'services')
  AND indexname LIKE 'uq_%'
ORDER BY tablename, indexname;

-- A5. Verify authenticated grants (SELECT, INSERT, UPDATE only; NO DELETE; anon/PUBLIC excluded)
SELECT
    grantee,
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN ('service_categories', 'services', 'service_costs')
  AND grantee IN ('PUBLIC', 'anon', 'authenticated', 'service_role')
GROUP BY grantee, table_name
ORDER BY table_name, grantee;

-- A6. Verify SECURITY DEFINER search_path locks and triggers
SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'can_edit_company_services',
      'guard_service_metadata_changes',
      'guard_service_cost_changes',
      'seed_default_service_catalog_metadata',
      'import_services_batch'
  )
ORDER BY p.proname;

-- A7. Verify RLS policies across all 3 service tables
SELECT
    tablename,
    policyname,
    cmd,
    roles
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename IN ('service_categories', 'services', 'service_costs')
ORDER BY tablename, cmd, policyname;

-- =============================================================================
-- PART B: Transactional Isolation, Cost Confidentiality, Duplicate & RBAC Tests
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
    v_unit_b uuid;
    v_srv_a uuid;
    v_visible_count integer;
    v_rows integer;
    v_blocked boolean;
    v_import_res jsonb;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm33-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_admin, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm33-admin@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm33-estimator@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm33-viewer@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm33-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Company A and initial owner through the authorized onboarding RPC
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a
    FROM public.create_company_with_owner('Verify M33 Co A');
    v_comp_a := v_company_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a, v_admin, 'admin', true),
        (v_comp_a, v_estimator, 'estimator', true),
        (v_comp_a, v_viewer, 'viewer', true);

    INSERT INTO public.service_categories (company_id, name, created_by)
    VALUES (v_comp_a, 'Point Wiring', v_owner)
    RETURNING id INTO v_cat_a;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES (v_comp_a, 'Point', 'pt', v_owner)
    RETURNING id INTO v_unit_a;

    INSERT INTO public.services (
        company_id, category_id, unit_id, name, service_code, selling_price, gst_rate, sac_code, created_by
    )
    VALUES (
        v_comp_a, v_cat_a, v_unit_a, 'Concealed Light Point Wiring', 'SRV-PT-01', 450.00, 18.00, '995461', v_owner
    )
    RETURNING id INTO v_srv_a;

    INSERT INTO public.service_costs (service_id, company_id, cost_price, updated_by)
    VALUES (v_srv_a, v_comp_a, 280.50, v_owner);

    -- Create Company B and outsider owner via authorized onboarding RPC
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b
    FROM public.create_company_with_owner('Verify M33 Co B');
    v_comp_b := v_company_b.id;

    INSERT INTO public.service_categories (company_id, name, created_by)
    VALUES (v_comp_b, 'Other Co Service Category', v_outsider)
    RETURNING id INTO v_cat_b;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES (v_comp_b, 'Other Unit', 'ou', v_outsider)
    RETURNING id INTO v_unit_b;

    -- 1. Cross-company composite FKs MUST reject Co B's category or unit inside Co A
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        INSERT INTO public.services (company_id, category_id, name, created_by)
        VALUES (v_comp_a, v_cat_b, 'Bad Category FK Service', v_owner);
    EXCEPTION
        WHEN foreign_key_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: cross-company service category FK violation did not occur';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.services (company_id, unit_id, name, created_by)
        VALUES (v_comp_a, v_unit_b, 'Bad Unit FK Service', v_owner);
    EXCEPTION
        WHEN foreign_key_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: cross-company unit FK violation did not occur';
    END IF;

    -- 2. Database-level duplicate protection (code + case-insensitive name + batch RPC)
    v_blocked := false;
    BEGIN
        INSERT INTO public.services (company_id, name, service_code, created_by)
        VALUES (v_comp_a, 'Unique Name Different Case Code', '  srv-pt-01 ', v_owner);
    EXCEPTION
        WHEN unique_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: duplicate service_code was allowed';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.services (company_id, name, created_by)
        VALUES (v_comp_a, 'concealed light point wiring', v_owner);
    EXCEPTION
        WHEN unique_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: duplicate service name (without code) was allowed';
    END IF;

    v_blocked := false;
    BEGIN
        PERFORM public.import_services_batch(
            v_comp_a,
            jsonb_build_array(jsonb_build_object('name', 'Concealed Light Point Wiring', 'selling_price', '999.00')),
            false
        );
    EXCEPTION
        WHEN unique_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: import_services_batch allowed duplicate with p_skip_duplicates=false';
    END IF;

    SELECT public.import_services_batch(
        v_comp_a,
        jsonb_build_array(jsonb_build_object('name', 'Concealed Light Point Wiring', 'selling_price', '999.00')),
        true
    ) INTO v_import_res;
    IF COALESCE((v_import_res->>'inserted_count')::integer, -1) <> 0
       OR COALESCE((v_import_res->>'skipped_duplicate_count')::integer, -1) <> 1 THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: unexpected skip_duplicates result %', v_import_res;
    END IF;

    -- 3. Estimator: views & edits permitted fields, CANNOT read/write cost_price, import or archive
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.services WHERE id = v_srv_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Estimator should view company service';
    END IF;

    UPDATE public.services SET description = 'Updated labour scope by estimator' WHERE id = v_srv_a;

    SELECT count(*) INTO v_visible_count FROM public.service_costs WHERE service_id = v_srv_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator read internal service_costs rows';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.service_costs (service_id, company_id, cost_price, updated_by)
        VALUES (v_srv_a, v_comp_a, 100.00, v_estimator);
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator inserted service_costs row';
    END IF;

    v_blocked := false;
    BEGIN
        UPDATE public.services SET is_active = false WHERE id = v_srv_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator archived service via direct UPDATE';
    END IF;

    v_blocked := false;
    BEGIN
        UPDATE public.services SET company_id = v_comp_b WHERE id = v_srv_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: services.company_id modification succeeded';
    END IF;

    v_blocked := false;
    BEGIN
        PERFORM public.import_services_batch(
            v_comp_a,
            jsonb_build_array(jsonb_build_object('name', 'Estimator Import Blocked', 'selling_price', '50.00')),
            false
        );
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator executed import_services_batch';
    END IF;

    -- 4. Viewer: strictly read-only on services, zero access to service_costs
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.services WHERE id = v_srv_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Viewer should read company service';
    END IF;

    SELECT count(*) INTO v_visible_count FROM public.service_costs WHERE service_id = v_srv_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Viewer read internal service_costs rows';
    END IF;

    v_blocked := false;
    BEGIN
        INSERT INTO public.services (company_id, name, created_by)
        VALUES (v_comp_a, 'Blocked By Viewer', v_viewer);
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Viewer inserted service';
    END IF;

    -- 5. Admin: reads/updates cost_price, archives/restores; permanent DELETE blocked
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_admin::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_admin::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.service_costs WHERE service_id = v_srv_a;
    IF v_visible_count <> 1 THEN
        RAISE EXCEPTION 'Admin should read company internal cost row';
    END IF;

    UPDATE public.service_costs SET cost_price = 295.00, updated_by = v_admin WHERE service_id = v_srv_a;
    UPDATE public.services SET is_active = false WHERE id = v_srv_a;
    UPDATE public.services SET is_active = true WHERE id = v_srv_a;

    v_blocked := false;
    BEGIN
        DELETE FROM public.services WHERE id = v_srv_a;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Permanent DELETE succeeded on services';
    END IF;

    -- 6. Cross-tenant outsider sees 0 rows and updates 0 rows on Company A
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_visible_count FROM public.services WHERE id = v_srv_a;
    IF v_visible_count <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider read Company A service';
    END IF;

    UPDATE public.services SET name = 'Tampered Service' WHERE id = v_srv_a;
    GET DIAGNOSTICS v_rows = ROW_COUNT;
    IF v_rows <> 0 THEN
        RAISE EXCEPTION 'ISOLATION FAILURE: Outsider updated Company A service';
    END IF;

    -- 7. Anonymous role has zero access
    RESET ROLE;
    SET LOCAL ROLE anon;
    v_blocked := false;
    BEGIN
        PERFORM 1 FROM public.services LIMIT 1;
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: anon role accessed public.services';
    END IF;

    RESET ROLE;
    RAISE NOTICE 'Milestone 3.3 verification PASSED: services schema, composite FKs, DB duplicate guards, cost confidentiality, grants, RLS, RBAC, and tenant isolation confirmed.';
END $$;

ROLLBACK;
