-- ============================================================================
-- Verification Script for 0023_quotation_draft_idempotency.sql
-- Run Part A (read-only) first, then Part B (transactional ROLLBACK).
-- ============================================================================

-- ========================= PART A: READ-ONLY CHECKS =========================

-- A1. Confirm table exists with RLS enabled
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'quotation_draft_idempotency_keys';

-- A2. Confirm authenticated only holds SELECT privilege (zero INSERT/UPDATE/DELETE)
SELECT
    grantee,
    privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name = 'quotation_draft_idempotency_keys'
  AND grantee IN ('anon', 'authenticated')
ORDER BY grantee, privilege_type;

-- A3. Confirm save_quotation_draft_idempotent SECURITY DEFINER + search_path=''
SELECT
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS identity_args,
    p.prosecdef AS is_security_definer,
    p.proconfig AS config_settings
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN ('save_quotation_draft', 'save_quotation_draft_idempotent')
ORDER BY p.proname;


-- ================= PART B: TRANSACTIONAL SECURITY TESTS =====================
BEGIN;

DO $$
DECLARE
    v_user_a uuid := '99230000-0000-4000-8000-000000000001';
    v_user_b uuid := '99230000-0000-4000-8000-000000000002';
    v_comp_a_rec public.companies;
    v_comp_b_rec public.companies;
    v_cust_a_id uuid;
    v_req_1 uuid := '99230000-0000-4000-8000-000000000101';
    v_req_2 uuid := '99230000-0000-4000-8000-000000000102';
    v_hash_1 text := pg_catalog.repeat('a', 64);
    v_hash_2 text := pg_catalog.repeat('b', 64);
    v_header jsonb;
    v_items jsonb;
    v_res_1 jsonb;
    v_res_replay jsonb;
    v_res_new jsonb;
    v_q_count_before integer;
    v_q_count_after integer;
    v_err_code text;
BEGIN
    INSERT INTO auth.users (id, email, raw_user_meta_data)
    VALUES
        (v_user_a, 'v0023-a@wirequote.test', '{}'::jsonb),
        (v_user_b, 'v0023-b@wirequote.test', '{}'::jsonb);

    -- Create Company A as User A
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_a::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    v_comp_a_rec := public.create_company_with_owner('Verify 0023 Co A', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'V23A-', NULL);

    -- Create customer in Company A
    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_a_rec.id, 'business', 'V0023 Customer', 'Maharashtra', v_user_a)
    RETURNING id INTO v_cust_a_id;

    -- Create Company B as User B
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_b::text, true);
    v_comp_b_rec := public.create_company_with_owner('Verify 0023 Co B', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'V23B-', NULL);

    -- Back to User A
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_a::text, true);

    v_header := jsonb_build_object(
        'customer_id', v_cust_a_id,
        'title', 'Idempotency Test Quote',
        'quotation_date', '2026-12-22',
        'gst_pricing_mode', 'exclusive',
        'tax_mode', 'auto',
        'discount_type', 'none',
        'discount_value', 0
    );
    v_items := jsonb_build_array(
        jsonb_build_object(
            'item_type', 'custom',
            'name', '4C 16 sq mm Cable',
            'unit_name', 'Mtr',
            'quantity', 10,
            'unit_price', 450,
            'gst_rate', 18,
            'tax_treatment', 'taxable',
            'discount_type', 'none',
            'discount_value', 0
        )
    );

    -- 1. First draft creation succeeds with idempotent_replay=false
    v_res_1 := public.save_quotation_draft_idempotent(
        v_comp_a_rec.id, v_req_1, v_hash_1, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
    );
    IF (v_res_1 ->> 'idempotent_replay')::boolean IS NOT FALSE THEN
        RAISE EXCEPTION 'Expected first call idempotent_replay=false';
    END IF;

    SELECT COUNT(*) INTO v_q_count_before FROM public.quotations WHERE company_id = v_comp_a_rec.id;

    -- 2. Same request ID + same payload hash returns ORIGINAL id without new row or number
    v_res_replay := public.save_quotation_draft_idempotent(
        v_comp_a_rec.id, v_req_1, v_hash_1, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
    );
    IF (v_res_replay ->> 'idempotent_replay')::boolean IS NOT TRUE
       OR (v_res_replay ->> 'id') <> (v_res_1 ->> 'id') THEN
        RAISE EXCEPTION 'Expected idempotent replay to return original quotation id';
    END IF;

    SELECT COUNT(*) INTO v_q_count_after FROM public.quotations WHERE company_id = v_comp_a_rec.id;
    IF v_q_count_after <> v_q_count_before THEN
        RAISE EXCEPTION 'Idempotent replay created duplicate quotation row!';
    END IF;

    -- 3. Same request ID + DIFFERENT actual payload raises 23505 EVEN WITH identical forged client hash!
    BEGIN
        PERFORM public.save_quotation_draft_idempotent(
            v_comp_a_rec.id,
            v_req_1,
            v_hash_1,
            NULL,
            NULL,
            v_header || jsonb_build_object('title', 'Tampered Title Under Same Key'),
            '[]'::jsonb,
            v_items,
            NULL
        );
        RAISE EXCEPTION 'Expected 23505 conflict on reused request id with modified payload despite forged client hash';
    EXCEPTION WHEN SQLSTATE '23505' THEN
        NULL;
    END;

    -- 3b. Same request ID + DIFFERENT client hash with SAME actual payload still replays safely (DB hash is authoritative)
    v_res_replay := public.save_quotation_draft_idempotent(
        v_comp_a_rec.id, v_req_1, v_hash_2, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
    );
    IF (v_res_replay ->> 'idempotent_replay')::boolean IS NOT TRUE
       OR (v_res_replay ->> 'id') <> (v_res_1 ->> 'id') THEN
        RAISE EXCEPTION 'Expected DB-side hash replay to return original quotation id';
    END IF;

    -- 4. Different request ID with IDENTICAL content creates a NEW intentional quotation
    v_res_new := public.save_quotation_draft_idempotent(
        v_comp_a_rec.id, v_req_2, v_hash_1, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
    );
    IF (v_res_new ->> 'id') = (v_res_1 ->> 'id') THEN
        RAISE EXCEPTION 'Expected new request id to create a distinct quotation';
    END IF;

    -- 5. Cross-company replay by User B into Company A is rejected (42501)
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_b::text, true);
    BEGIN
        PERFORM public.save_quotation_draft_idempotent(
            v_comp_a_rec.id, v_req_1, v_hash_1, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
        );
        RAISE EXCEPTION 'Expected cross-company replay rejection';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 6. Cross-user replay inside same company is rejected (42501)
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_a::text, true);
    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES (v_comp_a_rec.id, v_user_b, 'estimator', true);

    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_b::text, true);
    BEGIN
        PERFORM public.save_quotation_draft_idempotent(
            v_comp_a_rec.id, v_req_1, v_hash_1, NULL, NULL, v_header, '[]'::jsonb, v_items, NULL
        );
        RAISE EXCEPTION 'Expected cross-user replay rejection';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    RAISE NOTICE 'VERIFY_0023_PART_B_PASSED';
END $$;

ROLLBACK;
