-- WireQuote Milestone 3.5 Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe DB schema, RBAC, default-template uniqueness,
-- cross-company FK & storage-path guard, template versioning & storage RLS checks)
-- in Supabase Dashboard SQL Editor after applying 0010_quotation_document_templates.sql.

-- =============================================================================
-- PART A: Schema, RLS, Grants, Storage Policies & SECURITY DEFINER Verification (Read-Only)
-- =============================================================================

-- A1. Verify table & column extensions exist with RLS enabled
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('quotation_document_templates', 'quotations')
ORDER BY c.relname;

SELECT
    column_name,
    data_type,
    is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'quotations'
  AND column_name IN ('template_id', 'template_version')
ORDER BY column_name;

-- A2. Verify authenticated grants on quotation_document_templates & confirm 0009 revocations on quotations remain intact
SELECT
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS granted_privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND grantee = 'authenticated'
  AND table_name IN ('quotation_document_templates', 'quotations')
GROUP BY table_name
ORDER BY table_name;

SELECT
    column_name,
    privilege_type
FROM information_schema.column_privileges
WHERE table_schema = 'public'
  AND grantee = 'authenticated'
  AND table_name = 'quotation_document_templates'
  AND column_name IN ('is_default', 'template_version')
ORDER BY column_name, privilege_type;

-- A3. Verify SECURITY DEFINER functions lock search_path = ''
SELECT
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'guard_quotation_document_template_changes',
      'seed_default_quotation_document_templates',
      'set_default_quotation_document_template',
      'set_quotation_document_template'
  )
ORDER BY p.proname, arguments;

-- A4. Verify company-assets bucket remains private and policies allow logo, letterhead, signature
SELECT id, name, public, file_size_limit, allowed_mime_types
FROM storage.buckets
WHERE id = 'company-assets';

SELECT
    polname AS policy_name,
    CASE polcmd
        WHEN 'r' THEN 'SELECT'
        WHEN 'a' THEN 'INSERT'
        WHEN 'w' THEN 'UPDATE'
        WHEN 'd' THEN 'DELETE'
        ELSE 'ALL'
    END AS command,
    pg_get_expr(polqual, polrelid) AS using_expression,
    pg_get_expr(polwithcheck, polrelid) AS with_check_expression
FROM pg_policy
WHERE polrelid = 'storage.objects'::regclass
  AND polname LIKE 'company_assets_%'
ORDER BY polname;

-- =============================================================================
-- PART B: Transactional Multi-Tenant Template, Storage-Path, Versioning & RBAC Verification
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
    v_quote_id uuid;
    v_save_res jsonb;
    v_classic_id uuid;
    v_modern_id uuid;
    v_boq_id uuid;
    v_template_b_id uuid;
    v_updated_tpl public.quotation_document_templates;
    v_updated_quote public.quotations;
    v_count integer;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm35-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm35-est@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm35-viewer@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm35-outsider@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Create Company A & members
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_a FROM public.create_company_with_owner('Verify M35 Co A');
    v_comp_a := v_company_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a, v_estimator, 'estimator', true),
        (v_comp_a, v_viewer, 'viewer', true);

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_a, 'business', 'M35 Co A Client', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_a;

    -- Seed starter templates idempotently for Company A
    PERFORM public.seed_default_quotation_document_templates(v_comp_a);
    PERFORM public.seed_default_quotation_document_templates(v_comp_a);

    SELECT COUNT(*) INTO v_count
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a;
    ASSERT v_count = 3, 'Expected exactly 3 starter templates after idempotent seed';

    SELECT id INTO v_classic_id
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a AND layout_key = 'classic_contractor';

    SELECT id INTO v_modern_id
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a AND layout_key = 'modern_professional';

    SELECT id INTO v_boq_id
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a AND layout_key = 'detailed_boq';

    -- Create Company B as outsider
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company_b FROM public.create_company_with_owner('Verify M35 Co B');
    v_comp_b := v_company_b.id;

    PERFORM public.seed_default_quotation_document_templates(v_comp_b);
    SELECT id INTO v_template_b_id
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_b
    LIMIT 1;

    -- Outsider CANNOT see Company A templates
    SELECT COUNT(*) INTO v_count
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a;
    ASSERT v_count = 0, 'Cross-company template visibility must be blocked by RLS';

    -- Owner updates Modern template -> template_version increments; rejects cross-company asset path
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    UPDATE public.quotation_document_templates
    SET accent_color = '#0369A1',
        header_text = 'ISO Certified Electrical Contractor',
        letterhead_path = v_comp_a::text || '/letterhead/head-1.png'
    WHERE id = v_modern_id
    RETURNING * INTO v_updated_tpl;

    ASSERT v_updated_tpl.template_version = 2, 'Expected template_version to increment to 2 on edit';

    v_blocked := false;
    BEGIN
        UPDATE public.quotation_document_templates
        SET letterhead_path = v_comp_b::text || '/letterhead/stolen.png'
        WHERE id = v_modern_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-company letterhead_path must be rejected by trigger';

    v_blocked := false;
    BEGIN
        UPDATE public.quotation_document_templates
        SET is_default = true
        WHERE id = v_classic_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct UPDATE to is_default must be denied by column privileges';

    v_blocked := false;
    BEGIN
        UPDATE public.quotation_document_templates
        SET template_version = 999
        WHERE id = v_classic_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct UPDATE to template_version must be denied by column privileges';

    -- Owner switches default template atomically
    SELECT * INTO v_updated_tpl
    FROM public.set_default_quotation_document_template(v_comp_a, v_modern_id);
    ASSERT v_updated_tpl.is_default = true, 'Expected Modern template to become default';

    SELECT COUNT(*) INTO v_count
    FROM public.quotation_document_templates
    WHERE company_id = v_comp_a AND is_default = true;
    ASSERT v_count = 1, 'Expected exactly one default template per company';

    -- Archiving active default template must be blocked
    v_blocked := false;
    BEGIN
        UPDATE public.quotation_document_templates
        SET is_active = false
        WHERE id = v_modern_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Archiving the active default template must be rejected';

    -- Estimator creates quotation, CAN set Company A template, CANNOT insert/update templates or switch default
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
            'title', 'Substation Wiring Package',
            'quotation_date', '2026-12-14',
            'currency_code', 'INR',
            'customer_type_snapshot', 'business',
            'customer_name_snapshot', 'M35 Co A Client'
        ),
        '[]'::jsonb,
        jsonb_build_array(
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'HT Termination Kit',
                'unit_name', 'Set',
                'quantity', 2.000,
                'unit_price', 1500.00,
                'gst_rate', 18.00,
                'sort_order', 0
            )
        ),
        'Internal estimator margin 14%'
    );
    v_quote_id := (v_save_res->>'id')::uuid;

    SELECT * INTO v_updated_quote
    FROM public.set_quotation_document_template(v_comp_a, v_quote_id, v_modern_id, 1);
    ASSERT v_updated_quote.template_id = v_modern_id, 'Expected quotation template_id to update';
    ASSERT v_updated_quote.template_version = 2, 'Expected quotation template_version snapshot = 2';
    ASSERT v_updated_quote.version = 2, 'Expected quotation version to increment to 2';

    -- Stale expected_version on template assignment must fail with 40001
    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_a, v_quote_id, v_classic_id, 1);
    EXCEPTION WHEN serialization_failure THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Stale expected_version must fail with serialization_failure (40001)';

    -- Estimator CANNOT assign Company B template to Company A quotation
    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_a, v_quote_id, v_template_b_id);
    EXCEPTION WHEN no_data_found THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-company template assignment to quotation must fail';

    v_blocked := false;
    BEGIN
        UPDATE public.quotation_document_templates SET document_title = 'HACKED' WHERE id = v_classic_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    IF NOT v_blocked THEN
        -- RLS USING hides row cleanly or rejects update; verify nothing changed
        SELECT COUNT(*) INTO v_count
        FROM public.quotation_document_templates
        WHERE id = v_classic_id AND document_title = 'HACKED';
        ASSERT v_count = 0, 'Estimator must NOT modify quotation_document_templates';
    END IF;

    v_blocked := false;
    BEGIN
        PERFORM public.set_default_quotation_document_template(v_comp_a, v_boq_id);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT set default document template';

    -- Viewer CANNOT assign quotation template or mutate templates
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_document_template(v_comp_a, v_quote_id, v_boq_id);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Viewer must NOT assign quotation document template';

    RAISE NOTICE 'Milestone 3.5 Part B verification succeeded cleanly.';
END $$;

ROLLBACK;
