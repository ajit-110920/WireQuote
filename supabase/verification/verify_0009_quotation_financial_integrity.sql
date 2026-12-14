-- WireQuote Migration 0009 Financial Integrity Verification Script
-- Execute Part A (read-only) and Part B (rollback-safe direct PostgREST/RPC tamper resistance,
-- GUC-free privilege revocation, archive RPC RBAC & historical snapshot preservation)
-- in Supabase Dashboard SQL Editor after applying 0009_quotation_financial_integrity.sql.

-- =============================================================================
-- PART A: Grants, Reconciliation Constraints & SECURITY DEFINER Verification (Read-Only)
-- =============================================================================

-- A1. Confirm authenticated ONLY holds SELECT across quotation tables (ZERO INSERT/UPDATE/DELETE)
SELECT
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS granted_privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND grantee = 'authenticated'
  AND table_name IN (
      'quotations',
      'quotation_sections',
      'quotation_items',
      'quotation_internal_notes'
  )
GROUP BY table_name
ORDER BY table_name;

-- A2. Confirm algebraic math CHECK constraints exist on quotations & quotation_items
SELECT
    conrelid::regclass::text AS table_name,
    conname AS constraint_name
FROM pg_constraint
WHERE conname IN ('chk_quotation_items_line_math', 'chk_quotations_totals_math')
ORDER BY table_name, constraint_name;

-- A3. Confirm SECURITY DEFINER RPCs lock search_path = '' and do not rely on writable GUCs
SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN ('save_quotation_draft', 'set_quotation_active_state', 'guard_quotation_changes')
ORDER BY p.proname;

-- =============================================================================
-- PART B: Bypass Rejection, Authoritative Math, Historical Snapshot & Archive RPC Checks
-- (Wrapped in BEGIN ... ROLLBACK so zero synthetic records persist)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_estimator uuid := gen_random_uuid();
    v_company public.companies;
    v_comp_id uuid;
    v_cust_id uuid;
    v_save_res jsonb;
    v_quote public.quotations;
    v_item public.quotation_items;
    v_blocked boolean;
BEGIN
    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated',
         'm009-owner@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb,
         timezone('utc', now()), timezone('utc', now())),
        (v_estimator, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated',
         'm009-est@example.com', 'not-a-hash', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb,
         timezone('utc', now()), timezone('utc', now()));

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_company FROM public.create_company_with_owner('Verify M009 Co');
    v_comp_id := v_company.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES (v_comp_id, v_estimator, 'estimator', true);

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_id, 'business', 'Original Snapshot Name', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_id;

    -- 1. Direct INSERT/UPDATE into quotations & quotation_items MUST be denied even for owner
    v_blocked := false;
    BEGIN
        INSERT INTO public.quotations (company_id, customer_id, quotation_number, sequence_number, title, customer_name_snapshot, created_by, updated_by)
        VALUES (v_comp_id, v_cust_id, 'BYPASS-0001', 1, 'Bypass Attempt', 'Fake', v_owner, v_owner);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct INSERT on quotations must be denied';

    v_blocked := false;
    BEGIN
        INSERT INTO public.quotation_items (company_id, quotation_id, item_type, name, quantity, unit_price, gst_rate, sort_order)
        VALUES (v_comp_id, gen_random_uuid(), 'custom', 'Fake Item', 1, 100, 18, 0);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct INSERT on quotation_items must be denied';

    -- 2. Calling save_quotation_draft with manipulated totals & forged customer snapshot MUST ignore them
    v_save_res := public.save_quotation_draft(
        v_comp_id,
        NULL,
        NULL,
        jsonb_build_object(
            'customer_id', v_cust_id,
            'title', 'Integrity Protected Draft',
            'quotation_date', '2026-12-14',
            'company_state', 'Maharashtra',
            'gst_pricing_mode', 'exclusive',
            'tax_mode', 'auto',
            'discount_type', 'fixed',
            'discount_value', 20.01,
            'customer_name_snapshot', 'FORGED CUSTOMER NAME',
            'gross_subtotal', 0.00,
            'taxable_amount', 0.00,
            'tax_amount', 0.00,
            'grand_total', 1.00
        ),
        '[]'::jsonb,
        jsonb_build_array(
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'Switchgear 18%',
                'unit_name', 'Nos',
                'quantity', 1.000,
                'unit_price', 100.00,
                'tax_treatment', 'taxable',
                'gst_rate', 18.00,
                'line_total', 0.01,
                'sort_order', 0
            ),
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'Earthing 5%',
                'unit_name', 'Nos',
                'quantity', 1.000,
                'unit_price', 100.00,
                'tax_treatment', 'taxable',
                'gst_rate', 5.00,
                'line_total', 0.01,
                'sort_order', 1
            ),
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'Exempt Charge',
                'unit_name', 'Nos',
                'quantity', 1.000,
                'unit_price', 100.00,
                'tax_treatment', 'exempt',
                'gst_rate', 0.00,
                'line_total', 0.01,
                'sort_order', 2
            )
        ),
        NULL
    );

    SELECT * INTO v_quote FROM public.quotations WHERE id = (v_save_res->>'id')::uuid;
    ASSERT v_quote.customer_name_snapshot = 'Original Snapshot Name', 'Snapshot must capture public.customers, not forged p_header';
    ASSERT v_quote.gross_subtotal = 300.00, 'Expected gross_subtotal 300.00';
    ASSERT v_quote.quote_discount_amount = 20.01, 'Expected quote_discount_amount 20.01';
    ASSERT v_quote.taxable_amount = 279.99, 'Expected taxable_amount 279.99';
    ASSERT v_quote.resolved_tax_supply = 'cgst_sgst', 'Expected cgst_sgst from Maharashtra matching state';
    ASSERT v_quote.tax_amount = 20.70, 'Expected mixed GST 20.70 (16.20 + 4.50)';
    ASSERT v_quote.cgst_amount = 10.35 AND v_quote.sgst_amount = 10.35, 'Expected CGST/SGST split 10.35 each';
    ASSERT v_quote.grand_total = 300.69, 'Expected grand_total 300.69 instead of tampered 1.00';

    SELECT * INTO v_item FROM public.quotation_items WHERE quotation_id = v_quote.id AND sort_order = 0;
    ASSERT v_item.line_quote_discount = 10.01 AND v_item.line_taxable_amount = 89.99 AND v_item.line_tax_amount = 16.20,
        'Expected largest-remainder paise discount allocation on line 0';

    -- 3. Historical snapshot preservation on normal edit vs explicit refresh
    UPDATE public.customers SET name = 'Renamed Later Corp' WHERE id = v_cust_id;

    v_save_res := public.save_quotation_draft(
        v_comp_id,
        v_quote.id,
        1,
        jsonb_build_object(
            'customer_id', v_cust_id,
            'title', 'Normal Draft Edit After Customer Rename',
            'quotation_date', '2026-12-14',
            'company_state', 'Maharashtra',
            'gst_pricing_mode', 'exclusive',
            'tax_mode', 'auto',
            'discount_type', 'none',
            'discount_value', 0
        ),
        '[]'::jsonb,
        '[]'::jsonb,
        NULL
    );
    SELECT * INTO v_quote FROM public.quotations WHERE id = v_quote.id;
    ASSERT v_quote.customer_name_snapshot = 'Original Snapshot Name',
        'Subsequent draft edit without customer change/refresh must preserve historical snapshot';

    v_save_res := public.save_quotation_draft(
        v_comp_id,
        v_quote.id,
        2,
        jsonb_build_object(
            'customer_id', v_cust_id,
            'refresh_customer_snapshot', true,
            'title', 'Explicit Customer Refresh Edit',
            'quotation_date', '2026-12-14',
            'company_state', 'Maharashtra',
            'gst_pricing_mode', 'exclusive',
            'tax_mode', 'auto',
            'discount_type', 'none',
            'discount_value', 0
        ),
        '[]'::jsonb,
        '[]'::jsonb,
        NULL
    );
    SELECT * INTO v_quote FROM public.quotations WHERE id = v_quote.id;
    ASSERT v_quote.customer_name_snapshot = 'Renamed Later Corp',
        'Explicit refresh_customer_snapshot=true must capture updated customer details authoritatively';

    -- 4. Direct UPDATE on quotations MUST be denied even with forged session GUC
    PERFORM set_config('wirequote.in_save_quotation_draft', 'true', true);
    v_blocked := false;
    BEGIN
        UPDATE public.quotations SET grand_total = 1.00 WHERE id = v_quote.id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct UPDATE on quotations must be denied by PostgreSQL privileges';

    -- 5. Narrow archive/restore RPC enforces owner/admin authorization cleanly
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_estimator::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_estimator::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.set_quotation_active_state(v_comp_id, v_quote.id, false);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT archive quotations via set_quotation_active_state';

    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_quote FROM public.set_quotation_active_state(v_comp_id, v_quote.id, false);
    ASSERT v_quote.is_active = false, 'Owner archive toggle via set_quotation_active_state RPC must succeed';

    RAISE NOTICE 'Migration 0009 Part B GUC-free privilege, authoritative math, and historical snapshot assertions passed.';
END $$;

ROLLBACK;
