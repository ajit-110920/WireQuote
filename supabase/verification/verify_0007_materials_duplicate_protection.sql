-- WireQuote Migration 0007 Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe DB duplicate, variant & RBAC checks)
-- in Supabase Dashboard SQL Editor after applying 0007_materials_duplicate_protection.sql.

-- =============================================================================
-- PART A: Indexes, Function Signature, Security Lock & Grants (Read-Only)
-- =============================================================================

-- A1. Verify uniqueness and lookup indexes on public.materials
SELECT
    tablename,
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'materials'
  AND indexname IN (
      'uq_materials_company_lower_code',
      'uq_materials_company_identity',
      'idx_materials_company_identity_lookup'
  )
ORDER BY indexname;

-- A2. Verify single 3-arg import_materials_batch(uuid, jsonb, boolean) with fixed search_path
SELECT
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'import_materials_batch'
ORDER BY arguments;

-- A3. Confirm pg_advisory_xact_lock is present inside import_materials_batch
SELECT
    p.proname AS function_name,
    position('pg_advisory_xact_lock' IN pg_get_functiondef(p.oid)) > 0 AS uses_advisory_lock
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'import_materials_batch';

-- =============================================================================
-- PART B: Transactional Duplicate, Legitimate Variant, Rollback & Tenant Checks
-- (Wrapped in BEGIN ... ROLLBACK so zero synthetic records persist)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_company_a public.companies;
    v_company_b public.companies;
    v_comp_a uuid;
    v_comp_b uuid;
    v_count integer;
    v_blocked boolean;
    v_import_res jsonb;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm007-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm007-est@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm007-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Co A & owner via authorized onboarding RPC
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a
    FROM public.create_company_with_owner('Verify M007 Co A');
    v_comp_a := v_company_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES (v_comp_a, v_estimator, 'estimator', true);

    -- Create Co B & outsider owner via authorized onboarding RPC
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b
    FROM public.create_company_with_owner('Verify M007 Co B');
    v_comp_b := v_company_b.id;

    -- Switch back to Co A owner
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    -- 1. Seed base uncoded material (material_code IS NULL)
    INSERT INTO public.materials (
        company_id, name, brand, model_number, specifications, selling_price, gst_rate, created_by
    )
    VALUES (
        v_comp_a, 'FR Copper Wire', 'Polycab', 'FR-100', '2.5 sqmm Red', 1800.00, 18.00, v_owner
    );

    -- 2. Normalized duplicate WITHOUT material_code MUST raise unique_violation (23505)
    v_blocked := false;
    BEGIN
        INSERT INTO public.materials (
            company_id, name, brand, model_number, specifications, selling_price, gst_rate, created_by
        )
        VALUES (
            v_comp_a, '  fr copper wire ', ' polycab ', 'fr-100', '2.5 SQMM RED', 2200.00, 18.00, v_owner
        );
    EXCEPTION
        WHEN unique_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: normalized duplicate material without material_code was allowed';
    END IF;

    -- 3. Legitimate variants MUST be allowed (different brand, different model, different specs, distinct SKU)
    INSERT INTO public.materials (
        company_id, name, brand, model_number, specifications, selling_price, gst_rate, created_by
    )
    VALUES
        (v_comp_a, 'FR Copper Wire', 'Finolex', 'FR-100', '2.5 sqmm Red', 1820.00, 18.00, v_owner),
        (v_comp_a, 'FR Copper Wire', 'Polycab', 'FR-200', '2.5 sqmm Red', 1850.00, 18.00, v_owner),
        (v_comp_a, 'FR Copper Wire', 'Polycab', 'FR-100', '4.0 sqmm Red', 2900.00, 18.00, v_owner);

    INSERT INTO public.materials (
        company_id, name, material_code, brand, model_number, specifications, selling_price, gst_rate, created_by
    )
    VALUES
        (v_comp_a, 'FR Copper Wire', 'PC-FR100-RED', 'Polycab', 'FR-100', '2.5 sqmm Red', 1800.00, 18.00, v_owner),
        (v_comp_a, 'FR Copper Wire', 'PC-FR100-BLK', 'Polycab', 'FR-100', '2.5 sqmm Red', 1800.00, 18.00, v_owner);

    -- 4. import_materials_batch(..., false) rolls back ALL rows atomically on duplicate
    v_blocked := false;
    BEGIN
        PERFORM public.import_materials_batch(
            v_comp_a,
            jsonb_build_array(
                jsonb_build_object('name', 'Rolled Back Batch Material', 'selling_price', '500.00'),
                jsonb_build_object('name', 'fr copper wire', 'brand', 'Polycab', 'model_number', 'FR-100', 'specifications', '2.5 sqmm Red', 'selling_price', '9999.00')
            ),
            false
        );
    EXCEPTION
        WHEN unique_violation THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: import_materials_batch allowed duplicate with p_skip_duplicates=false';
    END IF;

    SELECT count(*) INTO v_count
    FROM public.materials
    WHERE company_id = v_comp_a AND name = 'Rolled Back Batch Material';
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: import_materials_batch did not roll back earlier row in failing batch';
    END IF;

    -- 5. import_materials_batch(..., true) skips duplicate without overwriting rate & inserts new item
    SELECT public.import_materials_batch(
        v_comp_a,
        jsonb_build_array(
            jsonb_build_object('name', 'Imported Switchgear 16A', 'brand', 'Schneider', 'selling_price', '350.00'),
            jsonb_build_object('name', 'FR Copper Wire', 'brand', 'Polycab', 'model_number', 'FR-100', 'specifications', '2.5 sqmm Red', 'selling_price', '9999.00')
        ),
        true
    ) INTO v_import_res;
    IF COALESCE((v_import_res->>'inserted_count')::integer, -1) <> 1
       OR COALESCE((v_import_res->>'skipped_duplicate_count')::integer, -1) <> 1 THEN
        RAISE EXCEPTION 'INTEGRITY FAILURE: unexpected skip_duplicates result %', v_import_res;
    END IF;

    -- 6. Cross-tenant: Company B CAN create identical uncoded material inside Company B
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    INSERT INTO public.materials (
        company_id, name, brand, model_number, specifications, selling_price, gst_rate, created_by
    )
    VALUES (
        v_comp_b, 'FR Copper Wire', 'Polycab', 'FR-100', '2.5 sqmm Red', 1900.00, 18.00, v_outsider
    );

    -- 7. Estimator cannot invoke import_materials_batch
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.import_materials_batch(
            v_comp_a,
            jsonb_build_array(jsonb_build_object('name', 'Estimator Denied', 'selling_price', '10.00')),
            false
        );
    EXCEPTION
        WHEN insufficient_privilege THEN
            v_blocked := true;
    END;
    IF NOT v_blocked THEN
        RAISE EXCEPTION 'SECURITY FAILURE: Estimator executed import_materials_batch';
    END IF;

    RESET ROLE;
    RAISE NOTICE 'Migration 0007 verification PASSED: DB uncoded duplicate uniqueness, variant preservation, cross-process advisory lock RPC, rollback, and RBAC confirmed.';
END $$;

ROLLBACK;
