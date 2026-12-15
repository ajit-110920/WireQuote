-- WireQuote Verification Script for 0011_quotation_template_concurrency_guard.sql
-- Execute Part A (read-only) and Part B (rollback-safe) in Supabase Dashboard SQL Editor
-- after applying 0011_quotation_template_concurrency_guard.sql.

-- =============================================================================
-- PART A: Function Security & Hardened Definition Inspection (Read-Only)
-- =============================================================================
SELECT
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'set_quotation_document_template';

-- =============================================================================
-- PART B: Transactional Optimistic Concurrency Enforcement Check (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_company public.companies;
    v_comp_id uuid;
    v_cust_id uuid;
    v_quote_id uuid;
    v_classic_id uuid;
    v_modern_id uuid;
    v_save_res jsonb;
    v_updated public.quotations;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES (
        v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated',
        'verify-0011@example.com', 'not-a-hash', timezone('utc', now()),
        '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())
    );

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company FROM public.create_company_with_owner('Verify 0011 Co');
    v_comp_id := v_company.id;

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_id, 'individual', 'Verify 0011 Customer', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_id;

    PERFORM public.seed_default_quotation_document_templates(v_comp_id);
    SELECT id INTO v_classic_id FROM public.quotation_document_templates WHERE company_id = v_comp_id AND layout_key = 'classic_contractor';
    SELECT id INTO v_modern_id FROM public.quotation_document_templates WHERE company_id = v_comp_id AND layout_key = 'modern_professional';

    v_save_res := public.save_quotation_draft(
        v_comp_id,
        NULL,
        NULL,
        jsonb_build_object(
            'customer_id', v_cust_id,
            'title', 'Verify 0011 Concurrency',
            'quotation_date', '2026-12-15',
            'currency_code', 'INR',
            'customer_type_snapshot', 'individual',
            'customer_name_snapshot', 'Verify 0011 Customer'
        ),
        '[]'::jsonb,
        jsonb_build_array(
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'Conduit Supply',
                'unit_name', 'Nos',
                'quantity', 1.000,
                'unit_price', 500.00,
                'gst_rate', 18.00,
                'sort_order', 0
            )
        ),
        NULL
    );
    v_quote_id := (v_save_res->>'id')::uuid;

    -- 1. Omitting p_expected_version MUST fail with 40001
    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_id, v_quote_id, v_modern_id);
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Omitting p_expected_version must fail with serialization_failure (40001)';

    -- 2. Passing NULL or < 1 MUST fail with 40001
    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_id, v_quote_id, v_modern_id, NULL);
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'NULL p_expected_version must fail with serialization_failure (40001)';

    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_id, v_quote_id, v_modern_id, 0);
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'p_expected_version < 1 must fail with serialization_failure (40001)';

    -- 3. Matching version succeeds and bumps version to 2
    SELECT * INTO v_updated
    FROM public.set_quotation_document_template(v_comp_id, v_quote_id, v_modern_id, 1);
    ASSERT v_updated.template_id = v_modern_id, 'Template should update when expected_version matches';
    ASSERT v_updated.version = 2, 'Version must increment cleanly to 2';

    -- 4. Stale version 1 MUST fail with 40001
    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_id, v_quote_id, v_classic_id, 1);
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Stale expected_version must fail with serialization_failure (40001)';

    RAISE NOTICE 'Verification 0011 succeeded cleanly.';
END $$;

ROLLBACK;
