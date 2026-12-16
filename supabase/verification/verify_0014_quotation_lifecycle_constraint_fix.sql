-- WireQuote Milestone 3.6 Verification Script (Migration 0014)
-- Execute Part A (read-only) and Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor
-- after applying 0014_quotation_lifecycle_constraint_fix.sql.

-- =============================================================================
-- PART A: Constraint, Financial Integrity, Trigger & RLS Verification (Read-Only)
-- =============================================================================

-- A1. List all CHECK constraints on public.quotations; verify legacy quotations_status_check is gone
SELECT
    c.conname AS constraint_name,
    c.convalidated AS is_validated,
    pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'public'
  AND r.relname = 'quotations'
  AND c.contype = 'c'
ORDER BY c.conname;

-- A2. Assert quotations_status_check is absent and chk_quotations_status + financial constraints remain active
DO $$
DECLARE
    v_legacy_exists boolean;
    v_authoritative_def text;
BEGIN
    SELECT EXISTS (
        SELECT 1
        FROM pg_constraint c
        WHERE c.conrelid = 'public.quotations'::regclass
          AND c.conname = 'quotations_status_check'
    )
    INTO v_legacy_exists;

    ASSERT NOT v_legacy_exists, 'Legacy constraint quotations_status_check must be removed by migration 0014.';

    SELECT pg_get_constraintdef(c.oid)
    INTO v_authoritative_def
    FROM pg_constraint c
    WHERE c.conrelid = 'public.quotations'::regclass
      AND c.conname = 'chk_quotations_status'
      AND c.convalidated = true;

    ASSERT v_authoritative_def IS NOT NULL, 'Authoritative chk_quotations_status constraint must exist and be validated.';
    ASSERT v_authoritative_def ILIKE '%draft%'
       AND v_authoritative_def ILIKE '%sent%'
       AND v_authoritative_def ILIKE '%accepted%'
       AND v_authoritative_def ILIKE '%rejected%'
       AND v_authoritative_def ILIKE '%expired%'
       AND v_authoritative_def ILIKE '%superseded%',
       'chk_quotations_status must permit all 6 supported lifecycle statuses.';

    ASSERT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.quotations'::regclass AND conname = 'chk_quotations_totals_math'
    ), 'Financial integrity constraint chk_quotations_totals_math must remain enforced.';
    ASSERT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.quotations'::regclass AND conname = 'chk_quotations_payment_balance_math'
    ), 'Payment reconciliation constraint chk_quotations_payment_balance_math must remain enforced.';
END $$;

-- A3. Confirm authenticated still lacks direct INSERT/UPDATE/DELETE privileges on public.quotations
SELECT
    table_name,
    string_agg(privilege_type, ', ' ORDER BY privilege_type) AS granted_privileges
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND grantee = 'authenticated'
  AND table_name = 'quotations'
GROUP BY table_name;

-- =============================================================================
-- PART B: Transactional Lifecycle, Rejection & RBAC Verification (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_est uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_a_id uuid;
    v_cust_a uuid;
    v_q1_res jsonb;
    v_q2_res jsonb;
    v_q3_res jsonb;
    v_rev_res jsonb;
    v_q1_id uuid;
    v_q2_id uuid;
    v_q3_id uuid;
    v_rev_id uuid;
    v_q public.quotations;
    v_blocked boolean;
    v_test_key_id text := 'verify-0014-v1';
    v_test_secret text := 'verify-0014-synthetic-hmac-secret-32chars!';
    v_exp_epoch bigint;
    v_attempt_id uuid;
    v_attempt_hmac text;
    v_final_hmac text;
    v_snap_digest text;
    v_tb_digest text;
    v_pdf_path text;
    v_docx_path text;
    v_pdf_sha text := repeat('a', 64);
    v_docx_sha text := repeat('b', 64);
    v_snap_payload jsonb;
    v_tpl_snap jsonb;
    v_comp_snap jsonb;
    v_cust_snap jsonb;
    v_adv_snap jsonb;
BEGIN
    INSERT INTO private.document_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_test_key_id, v_test_secret, true);

    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'v0014-owner@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_est, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'v0014-est@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'v0014-viewer@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'v0014-outsider@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_comp_a FROM public.create_company_with_owner('Verify 0014 Co A');
    v_comp_a_id := v_comp_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a_id, v_est, 'estimator', true),
        (v_comp_a_id, v_viewer, 'viewer', true);

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_a_id, 'business', 'Verify 0014 Client', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_a;

    -- Create 3 drafts (Q1 -> accepted, Q2 -> rejected, Q3 -> sent -> draft rev R2 -> finalize R2 -> Q3 superseded & R2 expired)
    v_q1_res := public.save_quotation_draft(
        v_comp_a_id, NULL, NULL,
        jsonb_build_object('customer_id', v_cust_a, 'title', 'Q1 Accept Flow', 'quotation_date', '2026-12-15', 'company_state', 'Maharashtra', 'place_of_supply_state', 'Maharashtra'),
        '[]'::jsonb,
        jsonb_build_array(jsonb_build_object('item_type', 'custom', 'name', 'Panel', 'unit_name', 'Set', 'quantity', 1, 'unit_price', 10000.00, 'gst_rate', 18.00, 'sort_order', 0)),
        NULL
    );
    v_q1_id := (v_q1_res->>'id')::uuid;

    v_q2_res := public.save_quotation_draft(
        v_comp_a_id, NULL, NULL,
        jsonb_build_object('customer_id', v_cust_a, 'title', 'Q2 Reject Flow', 'quotation_date', '2026-12-15', 'company_state', 'Maharashtra', 'place_of_supply_state', 'Maharashtra'),
        '[]'::jsonb,
        jsonb_build_array(jsonb_build_object('item_type', 'custom', 'name', 'Cable', 'unit_name', 'Meter', 'quantity', 10, 'unit_price', 500.00, 'gst_rate', 18.00, 'sort_order', 0)),
        NULL
    );
    v_q2_id := (v_q2_res->>'id')::uuid;

    v_q3_res := public.save_quotation_draft(
        v_comp_a_id, NULL, NULL,
        jsonb_build_object('customer_id', v_cust_a, 'title', 'Q3 Revise & Expire Flow', 'quotation_date', '2026-12-15', 'company_state', 'Maharashtra', 'place_of_supply_state', 'Maharashtra'),
        '[]'::jsonb,
        jsonb_build_array(jsonb_build_object('item_type', 'custom', 'name', 'MCB', 'unit_name', 'Nos', 'quantity', 5, 'unit_price', 1000.00, 'gst_rate', 18.00, 'sort_order', 0)),
        NULL
    );
    v_q3_id := (v_q3_res->>'id')::uuid;

    v_exp_epoch := floor(extract(epoch from (timezone('utc', now()) + interval '5 minutes')))::bigint;

    -- Helper loop to finalize Q1, Q2, Q3 into 'sent' cleanly via attested flow
    FOR v_q IN
        SELECT * FROM public.quotations WHERE id IN (v_q1_id, v_q2_id, v_q3_id) ORDER BY created_at
    LOOP
        v_attempt_id := gen_random_uuid();
        v_pdf_path := v_comp_a_id::text || '/quotations/' || v_q.id::text || '/final/' || v_attempt_id::text || '/quotation.pdf';
        v_docx_path := v_comp_a_id::text || '/quotations/' || v_q.id::text || '/final/' || v_attempt_id::text || '/quotation.docx';

        v_snap_payload := jsonb_build_object(
            'quotation_id', v_q.id, 'quotation_number', v_q.quotation_number,
            'version', 2, 'revision_number', v_q.revision_number,
            'currency_code', v_q.currency_code, 'status', 'sent', 'is_finalized', true,
            'items', jsonb_build_array(jsonb_build_object('name', 'Item', 'line_total', v_q.grand_total)),
            'gross_subtotal', v_q.gross_subtotal, 'item_discount_total', v_q.item_discount_total,
            'net_before_quote_discount', v_q.net_before_quote_discount, 'quote_discount_amount', v_q.quote_discount_amount,
            'taxable_amount', v_q.taxable_amount, 'tax_amount', v_q.tax_amount,
            'cgst_amount', v_q.cgst_amount, 'sgst_amount', v_q.sgst_amount, 'igst_amount', v_q.igst_amount,
            'grand_total', v_q.grand_total,
            'requested_advance_type', v_q.requested_advance_type, 'requested_advance_value', v_q.requested_advance_value,
            'requested_advance_amount', v_q.requested_advance_amount,
            'total_received', v_q.total_received, 'outstanding_balance', v_q.outstanding_balance
        );
        v_tpl_snap := jsonb_build_object('layout_key', 'classic_contractor');
        v_comp_snap := jsonb_build_object('id', v_comp_a_id, 'name', 'Verify 0014 Co A', 'logo_path', v_comp_a.logo_path);
        v_cust_snap := jsonb_build_object('id', v_cust_a, 'name', 'Verify 0014 Client');
        v_adv_snap := jsonb_build_object(
            'currency_code', v_q.currency_code, 'grand_total', v_q.grand_total,
            'requested_advance_type', v_q.requested_advance_type, 'requested_advance_value', v_q.requested_advance_value,
            'requested_advance_amount', v_q.requested_advance_amount,
            'total_received', v_q.total_received, 'outstanding_balance', v_q.outstanding_balance
        );

        RESET ROLE;
        v_attempt_hmac := private._hmac_sha256_hex(
            v_test_secret,
            array_to_string(ARRAY['wirequote:attempt:v1', v_test_key_id, lower(v_comp_a_id::text), lower(v_q.id::text), '1', lower(v_attempt_id::text), v_pdf_path, v_docx_path, v_exp_epoch::text], E'\n')
        );
        v_snap_digest := encode(sha256(convert_to(public._canonical_json_text(v_snap_payload), 'UTF8')), 'hex');
        v_tb_digest := encode(sha256(convert_to(public._canonical_json_text(jsonb_build_object('company', v_comp_snap, 'template', v_tpl_snap)), 'UTF8')), 'hex');
        v_final_hmac := private._hmac_sha256_hex(
            v_test_secret,
            array_to_string(ARRAY['wirequote:finalize:v1', v_test_key_id, lower(v_comp_a_id::text), lower(v_q.id::text), '1', lower(v_attempt_id::text), v_pdf_path, v_docx_path, v_pdf_sha, v_docx_sha, '1024', '2048', v_snap_digest, v_tb_digest, v_exp_epoch::text], E'\n')
        );
        SET LOCAL ROLE authenticated;

        PERFORM public.begin_quotation_finalization_attempt(v_comp_a_id, v_q.id, 1, v_attempt_id, v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, v_attempt_hmac);
        INSERT INTO storage.objects (bucket_id, name, owner, metadata) VALUES
            ('quotation-documents', v_pdf_path, v_owner, '{"mimetype":"application/pdf"}'::jsonb),
            ('quotation-documents', v_docx_path, v_owner, '{"mimetype":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}'::jsonb);

        PERFORM public.finalize_and_issue_quotation(
            v_comp_a_id, v_q.id, 1, v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, v_final_hmac,
            v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
            '3.6.0', v_pdf_path, v_pdf_sha, 1024, v_docx_path, v_docx_sha, 2048
        );
    END LOOP;

    -- Test 'sent' -> 'accepted' (previously failed with quotations_status_check!)
    SELECT * INTO v_q FROM public.transition_quotation_status(v_comp_a_id, v_q1_id, 'accepted', 2, 'Customer PO');
    ASSERT v_q.status = 'accepted', 'sent -> accepted must succeed cleanly';

    -- Test 'sent' -> 'rejected'
    SELECT * INTO v_q FROM public.transition_quotation_status(v_comp_a_id, v_q2_id, 'rejected', 2, 'Over budget');
    ASSERT v_q.status = 'rejected', 'sent -> rejected must succeed cleanly';

    -- Test 'sent' -> draft revision preserves Q3 as 'sent', then finalizing R2 transitions Q3 to 'superseded', and R2 -> 'expired'
    v_rev_res := public.create_quotation_revision(v_comp_a_id, v_q3_id, 2);
    v_rev_id := (v_rev_res->>'id')::uuid;
    SELECT * INTO v_q FROM public.quotations WHERE id = v_q3_id;
    ASSERT v_q.status = 'sent', 'Creating unissued draft revision must keep Q3 as sent';

    SELECT * INTO v_q FROM public.quotations WHERE id = v_rev_id;
    v_attempt_id := gen_random_uuid();
    v_pdf_path := v_comp_a_id::text || '/quotations/' || v_rev_id::text || '/final/' || v_attempt_id::text || '/quotation.pdf';
    v_docx_path := v_comp_a_id::text || '/quotations/' || v_rev_id::text || '/final/' || v_attempt_id::text || '/quotation.docx';
    v_snap_payload := jsonb_build_object(
        'quotation_id', v_rev_id, 'quotation_number', v_q.quotation_number,
        'version', 2, 'revision_number', 2,
        'currency_code', v_q.currency_code, 'status', 'sent', 'is_finalized', true,
        'items', jsonb_build_array(jsonb_build_object('name', 'MCB', 'line_total', v_q.grand_total)),
        'gross_subtotal', v_q.gross_subtotal, 'item_discount_total', v_q.item_discount_total,
        'net_before_quote_discount', v_q.net_before_quote_discount, 'quote_discount_amount', v_q.quote_discount_amount,
        'taxable_amount', v_q.taxable_amount, 'tax_amount', v_q.tax_amount,
        'cgst_amount', v_q.cgst_amount, 'sgst_amount', v_q.sgst_amount, 'igst_amount', v_q.igst_amount,
        'grand_total', v_q.grand_total,
        'requested_advance_type', v_q.requested_advance_type, 'requested_advance_value', v_q.requested_advance_value,
        'requested_advance_amount', v_q.requested_advance_amount,
        'total_received', v_q.total_received, 'outstanding_balance', v_q.outstanding_balance
    );
    v_comp_snap := jsonb_build_object('id', v_comp_a_id, 'name', 'Verify 0014 Co A', 'logo_path', v_comp_a.logo_path);
    v_cust_snap := jsonb_build_object('id', v_cust_a, 'name', 'Verify 0014 Client');
    v_adv_snap := jsonb_build_object(
        'currency_code', v_q.currency_code, 'grand_total', v_q.grand_total,
        'requested_advance_type', v_q.requested_advance_type, 'requested_advance_value', v_q.requested_advance_value,
        'requested_advance_amount', v_q.requested_advance_amount,
        'total_received', v_q.total_received, 'outstanding_balance', v_q.outstanding_balance
    );

    RESET ROLE;
    v_attempt_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(ARRAY['wirequote:attempt:v1', v_test_key_id, lower(v_comp_a_id::text), lower(v_rev_id::text), '1', lower(v_attempt_id::text), v_pdf_path, v_docx_path, v_exp_epoch::text], E'\n')
    );
    v_snap_digest := encode(sha256(convert_to(public._canonical_json_text(v_snap_payload), 'UTF8')), 'hex');
    v_tb_digest := encode(sha256(convert_to(public._canonical_json_text(jsonb_build_object('company', v_comp_snap, 'template', v_tpl_snap)), 'UTF8')), 'hex');
    v_final_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(ARRAY['wirequote:finalize:v1', v_test_key_id, lower(v_comp_a_id::text), lower(v_rev_id::text), '1', lower(v_attempt_id::text), v_pdf_path, v_docx_path, v_pdf_sha, v_docx_sha, '1024', '2048', v_snap_digest, v_tb_digest, v_exp_epoch::text], E'\n')
    );
    SET LOCAL ROLE authenticated;

    PERFORM public.begin_quotation_finalization_attempt(v_comp_a_id, v_rev_id, 1, v_attempt_id, v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, v_attempt_hmac);
    INSERT INTO storage.objects (bucket_id, name, owner, metadata) VALUES
        ('quotation-documents', v_pdf_path, v_owner, '{"mimetype":"application/pdf"}'::jsonb),
        ('quotation-documents', v_docx_path, v_owner, '{"mimetype":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}'::jsonb);

    PERFORM public.finalize_and_issue_quotation(
        v_comp_a_id, v_rev_id, 1, v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, v_final_hmac,
        v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
        '3.6.0', v_pdf_path, v_pdf_sha, 1024, v_docx_path, v_docx_sha, 2048
    );

    SELECT * INTO v_q FROM public.quotations WHERE id = v_q3_id;
    ASSERT v_q.status = 'superseded', 'Finalizing R2 must supersede unpaid open Q3 cleanly';

    SELECT * INTO v_q FROM public.transition_quotation_status(v_comp_a_id, v_rev_id, 'expired', 2, 'Validity lapsed');
    ASSERT v_q.status = 'expired', 'sent -> expired must succeed cleanly';

    -- Unsupported legacy/invalid statuses and invalid transitions MUST fail
    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_rev_id, 'approved', 3, 'Legacy');
    EXCEPTION WHEN data_exception THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Legacy/unsupported status approved must be rejected';

    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_rev_id, 'archived', 3, 'Legacy');
    EXCEPTION WHEN data_exception THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Legacy/unsupported status archived must be rejected';

    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_q1_id, 'rejected', 3, 'Invalid');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'accepted -> rejected invalid lifecycle transition must be rejected';

    -- Direct table CHECK test (as postgres, inside ROLLBACK) verifies legacy values are blocked at table level too
    RESET ROLE;
    v_blocked := false;
    BEGIN
        UPDATE public.quotations SET status = 'approved' WHERE id = v_q1_id;
    EXCEPTION WHEN check_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct table status = approved must fail chk_quotations_status';

    v_blocked := false;
    BEGIN
        UPDATE public.quotations SET status = 'bogus_status' WHERE id = v_q1_id;
    EXCEPTION WHEN check_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Direct table status = bogus_status must fail chk_quotations_status';

    -- Unauthorized RBAC checks (estimator cannot accept, viewer cannot expire, outsider cannot touch)
    PERFORM set_config('request.jwt.claim.sub', v_est::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_est::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_rev_id, 'accepted', 3, 'Unauth');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT mark quotation accepted';

    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_rev_id, 'expired', 3, 'Unauth');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Viewer must NOT transition quotation status';

    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_q1_id, 'expired', 3, 'Cross-tenant');
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Outsider must NOT transition another company quotation';

    RAISE NOTICE 'Migration 0014 Part B verification succeeded cleanly across all 6 lifecycle statuses.';
END $$;

ROLLBACK;
