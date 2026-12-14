-- WireQuote Milestone 3.4 Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe DB schema, atomic numbering,
-- concurrency, snapshot/FK integrity, internal notes confidentiality & RBAC checks)
-- in Supabase Dashboard SQL Editor after applying 0008_quotations.sql.

-- =============================================================================
-- PART A: Schema, RLS, Grants & SECURITY DEFINER Verification (Read-Only)
-- =============================================================================

-- A1. Verify required tables exist with RLS enabled
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'quotation_number_configs',
      'quotation_number_sequences',
      'quotations',
      'quotation_internal_notes',
      'quotation_sections',
      'quotation_items'
  )
ORDER BY c.relname;

-- A2. Verify authenticated role does NOT have DELETE grant on quotation tables
SELECT
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS granted_privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND grantee = 'authenticated'
  AND table_name IN (
      'quotation_number_configs',
      'quotation_number_sequences',
      'quotations',
      'quotation_internal_notes',
      'quotation_sections',
      'quotation_items'
  )
GROUP BY table_name
ORDER BY table_name;

-- A3. Verify SECURITY DEFINER helper functions lock search_path = ''
SELECT
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'can_edit_company_quotations',
      'guard_quotation_changes',
      'compute_quotation_financial_year',
      'format_quotation_number',
      'save_quotation_draft'
  )
ORDER BY p.proname, arguments;

-- =============================================================================
-- PART B: Atomic Numbering, Optimistic Concurrency, FK & RBAC Checks
-- (Wrapped in BEGIN ... ROLLBACK so zero synthetic records persist)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_company_a public.companies;
    v_company_b public.companies;
    v_comp_a uuid;
    v_comp_b uuid;
    v_cust_a uuid;
    v_cust_b uuid;
    v_mat_b uuid;
    v_save_res jsonb;
    v_quote_id uuid;
    v_sec_id uuid := gen_random_uuid();
    v_count integer;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm34-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm34-est@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm34-viewer@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm34-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Co A as owner via authorized onboarding RPC
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a FROM public.create_company_with_owner('Verify M34 Co A');
    v_comp_a := v_company_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a, v_estimator, 'estimator', true),
        (v_comp_a, v_viewer, 'viewer', true);

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_a, 'business', 'Co A Client', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_a;

    -- Create Co B as outsider via authorized onboarding RPC
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b FROM public.create_company_with_owner('Verify M34 Co B');
    v_comp_b := v_company_b.id;

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_b, 'individual', 'Co B Client', 'Karnataka', v_outsider)
    RETURNING id INTO v_cust_b;

    INSERT INTO public.materials (company_id, name, selling_price, gst_rate, created_by)
    VALUES (v_comp_b, 'Co B Secret Cable', 100.00, 18.00, v_outsider)
    RETURNING id INTO v_mat_b;

    -- 1. Estimator creates draft via save_quotation_draft (atomic number allocation + internal notes)
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_save_res := public.save_quotation_draft(
        v_comp_a,
        NULL,
        NULL,
        jsonb_build_object(
            'customer_id', v_cust_a,
            'title', 'Panel Wiring Draft',
            'quotation_date', '2026-12-14',
            'currency_code', 'INR',
            'customer_type_snapshot', 'business',
            'customer_name_snapshot', 'Co A Client',
            'taxable_amount', 1000.00,
            'tax_amount', 180.00,
            'grand_total', 1180.00
        ),
        jsonb_build_array(jsonb_build_object('id', v_sec_id, 'title', 'DB Section', 'sort_order', 0)),
        jsonb_build_array(
            jsonb_build_object(
                'section_id', v_sec_id,
                'item_type', 'custom',
                'name', 'Switchgear Assembly',
                'unit_name', 'Nos',
                'quantity', 2.500,
                'unit_price', 400.00,
                'gst_rate', 18.00,
                'line_gross', 1000.00,
                'line_net_amount', 1000.00,
                'line_taxable_amount', 1000.00,
                'line_tax_amount', 180.00,
                'line_total', 1180.00,
                'sort_order', 0
            )
        ),
        'Confidential margin check'
    );

    v_quote_id := (v_save_res->>'id')::uuid;
    ASSERT (v_save_res->>'version')::integer = 1, 'Expected version 1 on create';
    ASSERT (v_save_res->>'quotation_number') = 'WQ-26-27-0001', 'Expected FY 26-27 quotation number';

    -- Estimator CANNOT modify quotation_number_configs
    v_blocked := false;
    BEGIN
        INSERT INTO public.quotation_number_configs (company_id, prefix)
        VALUES (v_comp_a, 'HACK-')
        ON CONFLICT (company_id) DO UPDATE SET prefix = 'HACK-';
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT modify quotation_number_configs';

    -- Estimator CANNOT archive quotations or mutate quotation_number directly
    v_blocked := false;
    BEGIN
        UPDATE public.quotations SET is_active = false WHERE id = v_quote_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT archive quotations';

    v_blocked := false;
    BEGIN
        UPDATE public.quotations SET quotation_number = 'TAMPER-999' WHERE id = v_quote_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Quotation number must be immutable';

    -- Cross-company customer/material rejection inside transactional save
    v_blocked := false;
    BEGIN
        PERFORM public.save_quotation_draft(
            v_comp_a,
            v_quote_id,
            1,
            jsonb_build_object(
                'customer_id', v_cust_b,
                'title', 'Cross Co Customer Probe',
                'customer_name_snapshot', 'Co B Client'
            ),
            '[]'::jsonb,
            '[]'::jsonb,
            NULL
        );
    EXCEPTION WHEN foreign_key_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-company customer FK must be rejected';

    v_blocked := false;
    BEGIN
        PERFORM public.save_quotation_draft(
            v_comp_a,
            v_quote_id,
            1,
            jsonb_build_object(
                'customer_id', v_cust_a,
                'title', 'Cross Co Material Probe',
                'customer_name_snapshot', 'Co A Client'
            ),
            '[]'::jsonb,
            jsonb_build_array(
                jsonb_build_object(
                    'item_type', 'material',
                    'material_id', v_mat_b,
                    'name', 'Tampered Foreign Material',
                    'quantity', 1.000,
                    'unit_price', 100.00,
                    'gst_rate', 18.00,
                    'sort_order', 0
                )
            ),
            NULL
        );
    EXCEPTION WHEN foreign_key_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-company material FK must be rejected transactionally';

    -- Optimistic concurrency update succeeds with version=1 -> version=2, fails with stale version=1 (40001)
    v_save_res := public.save_quotation_draft(
        v_comp_a,
        v_quote_id,
        1,
        jsonb_build_object(
            'customer_id', v_cust_a,
            'title', 'Panel Wiring Draft v2',
            'customer_name_snapshot', 'Co A Client',
            'grand_total', 1180.00
        ),
        '[]'::jsonb,
        '[]'::jsonb,
        'Updated internal note'
    );
    ASSERT (v_save_res->>'version')::integer = 2, 'Expected version 2 after update';

    v_blocked := false;
    BEGIN
        PERFORM public.save_quotation_draft(
            v_comp_a,
            v_quote_id,
            1,
            jsonb_build_object(
                'customer_id', v_cust_a,
                'title', 'Stale Write Attempt',
                'customer_name_snapshot', 'Co A Client'
            ),
            '[]'::jsonb,
            '[]'::jsonb,
            NULL
        );
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Stale expected_version MUST fail with SQLSTATE 40001';

    -- 2. Viewer: can read quotation header, CANNOT read quotation_internal_notes or save draft
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_count FROM public.quotations WHERE id = v_quote_id;
    ASSERT v_count = 1, 'Viewer must read company quotation header';

    SELECT count(*) INTO v_count FROM public.quotation_internal_notes WHERE quotation_id = v_quote_id;
    ASSERT v_count = 0, 'Viewer must NOT read quotation_internal_notes';

    v_blocked := false;
    BEGIN
        PERFORM public.save_quotation_draft(
            v_comp_a,
            v_quote_id,
            2,
            jsonb_build_object('customer_id', v_cust_a, 'title', 'Viewer Tamper', 'customer_name_snapshot', 'Co A Client'),
            '[]'::jsonb,
            '[]'::jsonb,
            NULL
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Viewer must NOT save quotations';

    -- 3. Outsider (Co B): cannot read Co A quotation, internal notes, or sequences
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT count(*) INTO v_count FROM public.quotations WHERE id = v_quote_id;
    ASSERT v_count = 0, 'Cross-tenant outsider must NOT read Co A quotations';

    SELECT count(*) INTO v_count FROM public.quotation_number_sequences WHERE company_id = v_comp_a;
    ASSERT v_count = 0, 'Cross-tenant outsider must NOT read Co A sequences';

    -- 4. Owner can update numbering config & archive quotation cleanly
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    UPDATE public.quotation_number_configs
    SET prefix = 'ELX-', starting_number = 100
    WHERE company_id = v_comp_a;

    UPDATE public.quotations SET is_active = false WHERE id = v_quote_id;

    -- Direct DELETE on quotations remains blocked even for owner
    v_blocked := false;
    BEGIN
        DELETE FROM public.quotations WHERE id = v_quote_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct DELETE on quotations must be denied even for owner';

    RAISE NOTICE 'Milestone 3.4 Part B security, atomic numbering, and concurrency assertions passed.';
END $$;

ROLLBACK;
