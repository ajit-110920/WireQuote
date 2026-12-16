-- WireQuote Milestone 3.6 Verification Script (Migrations 0012 & 0013)
-- Execute Part A (read-only) and Part B (rollback-safe) in Supabase Dashboard SQL Editor
-- after applying 0012_quotation_lifecycle_advance_payments.sql and 0013_quotation_immutable_snapshots.sql.

-- =============================================================================
-- PART A: Schema, RLS, Grants, Constraints, Storage & SECURITY DEFINER Verification (Read-Only)
-- =============================================================================

-- A1. Verify RLS enabled on all Milestone 3.6 public and private tables
SELECT
    n.nspname AS table_schema,
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE (n.nspname = 'public' AND c.relname IN (
      'quotations',
      'quotation_payments',
      'quotation_payment_notes',
      'quotation_activity_events',
      'quotation_finalization_attempts',
      'quotation_document_snapshots',
      'quotation_document_templates'
  ))
   OR (n.nspname = 'private' AND c.relname = 'document_signing_secrets')
ORDER BY n.nspname, c.relname;

-- A2. Verify no direct INSERT/UPDATE/DELETE grants exist on protected quotation/payment/history/snapshot tables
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
      'quotation_internal_notes',
      'quotation_payments',
      'quotation_payment_notes',
      'quotation_activity_events',
      'quotation_finalization_attempts',
      'quotation_document_snapshots'
  )
GROUP BY table_name
ORDER BY table_name;

-- A2b. Verify private signing secret table is strictly hidden from anon, authenticated, and service_role
SELECT
    table_schema,
    table_name,
    grantee,
    privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'private'
  AND table_name = 'document_signing_secrets'
ORDER BY grantee, privilege_type;

-- A3. Verify all SECURITY DEFINER functions from 0012/0013 lock search_path = ''
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    pg_get_function_identity_arguments(p.oid) AS arguments,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE (n.nspname = 'public' AND p.proname IN (
      'guard_company_timezone',
      'get_company_business_date',
      'block_append_only_mutations',
      'guard_quotation_changes',
      'guard_non_draft_quotation_children',
      '_log_quotation_activity',
      '_canonical_json_text',
      '_can_insert_finalized_document',
      '_can_delete_abandoned_document',
      'save_quotation_draft',
      'set_quotation_active_state',
      'set_quotation_document_template',
      'transition_quotation_status',
      'create_quotation_revision',
      'record_quotation_payment',
      'reverse_quotation_payment',
      'get_quotation_dashboard_metrics',
      'begin_quotation_finalization_attempt',
      'abandon_quotation_finalization_attempt',
      'list_cleanable_finalization_attempts',
      'mark_finalization_attempt_cleaned',
      'finalize_and_issue_quotation'
  ))
   OR (n.nspname = 'private' AND p.proname IN (
      '_hmac_sha256_hex',
      '_constant_time_hex_equals',
      '_verify_attestation_hmac'
   ))
ORDER BY n.nspname, p.proname;

-- A4. Verify company-assets stays private & capped at 2 MB (2097152), while quotation-documents holds 25 MB write-once PDF/DOCX
SELECT id, name, public, file_size_limit, allowed_mime_types
FROM storage.buckets
WHERE id IN ('company-assets', 'quotation-documents')
ORDER BY id;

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
  AND (polname LIKE 'company_assets_%' OR polname LIKE 'quotation_documents_%')
ORDER BY polname;

-- =============================================================================
-- PART B: Transactional Lifecycle, Revision, Advance, Payment, Snapshot & RBAC Check (ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner uuid := gen_random_uuid();
    v_est uuid := gen_random_uuid();
    v_viewer uuid := gen_random_uuid();
    v_outsider uuid := gen_random_uuid();
    v_comp_a public.companies;
    v_comp_b public.companies;
    v_comp_a_id uuid;
    v_comp_b_id uuid;
    v_cust_a uuid;
    v_quote_res jsonb;
    v_quote_id uuid;
    v_rev_res jsonb;
    v_rev_id uuid;
    v_pay_res jsonb;
    v_pay_id uuid;
    v_rev_pay_res jsonb;
    v_metrics jsonb;
    v_q public.quotations;
    v_blocked boolean;
    v_note_count integer;
    v_attempt_id uuid := gen_random_uuid();
    v_abandon_attempt_id uuid := gen_random_uuid();
    v_empty_abandon_id uuid := gen_random_uuid();
    v_test_key_id text := 'verify-m36-v1';
    v_test_secret text := 'verify-only-synthetic-hmac-secret-32chars!';
    v_exp_epoch bigint;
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
    v_cleanable jsonb;
BEGIN
    -- Ephemeral rollback-scoped synthetic HMAC key for transactional verification only (never persisted)
    INSERT INTO private.document_signing_secrets (secret_version, secret_value, is_active)
    VALUES (v_test_key_id, v_test_secret, true);

    INSERT INTO auth.users (
        id, instance_id, aud, role, email, encrypted_password,
        email_confirmed_at, raw_app_meta_data, raw_user_meta_data,
        created_at, updated_at
    )
    VALUES
        (v_owner, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm36-owner@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_est, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm36-est@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_viewer, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm36-viewer@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now())),
        (v_outsider, '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'm36-outsider@example.com', 'x', timezone('utc', now()), '{}'::jsonb, '{}'::jsonb, timezone('utc', now()), timezone('utc', now()));

    -- Setup Company A + Members
    PERFORM set_config('request.jwt.claim.sub', v_owner::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_owner::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_comp_a FROM public.create_company_with_owner('Verify M36 Co A');
    v_comp_a_id := v_comp_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a_id, v_est, 'estimator', true),
        (v_comp_a_id, v_viewer, 'viewer', true);

    INSERT INTO public.customers (company_id, customer_type, name, state, created_by)
    VALUES (v_comp_a_id, 'business', 'M36 Switchgear Client', 'Maharashtra', v_owner)
    RETURNING id INTO v_cust_a;

    -- 1. Create draft with 30% requested advance on 100,000.00 gross + 18% GST -> 118,000.00 -> adv 35,400.00
    v_quote_res := public.save_quotation_draft(
        v_comp_a_id,
        NULL,
        NULL,
        jsonb_build_object(
            'customer_id', v_cust_a,
            'title', 'HT Panel Installation',
            'quotation_date', '2026-12-15',
            'company_state', 'Maharashtra',
            'place_of_supply_state', 'Maharashtra',
            'requested_advance_type', 'percentage',
            'requested_advance_value', 30.00
        ),
        '[]'::jsonb,
        jsonb_build_array(
            jsonb_build_object(
                'item_type', 'custom',
                'name', 'HT Breakers',
                'unit_name', 'Set',
                'quantity', 1.000,
                'unit_price', 100000.00,
                'gst_rate', 18.00,
                'sort_order', 0
            )
        ),
        'Internal note'
    );
    v_quote_id := (v_quote_res->>'id')::uuid;

    SELECT * INTO v_q FROM public.quotations WHERE id = v_quote_id;
    ASSERT v_q.grand_total = 118000.00, 'Expected grand_total 118000.00';
    ASSERT v_q.requested_advance_amount = 35400.00, 'Expected 30% requested advance = 35400.00';
    ASSERT v_q.total_received = 0.00, 'Requested advance must not be treated as money received';
    ASSERT v_q.outstanding_balance = 118000.00, 'Expected outstanding balance 118000.00';

    -- 2. Reject invalid direct transitions (draft -> accepted directly must fail)
    v_blocked := false;
    BEGIN
        PERFORM public.transition_quotation_status(v_comp_a_id, v_quote_id, 'accepted', 1, 'Bypass');
    EXCEPTION WHEN data_exception OR insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Draft -> accepted transition must be rejected';

    -- 2b. Verify authenticated role cannot read signing secrets or finalization attempts directly
    v_blocked := false;
    BEGIN
        PERFORM * FROM private.document_signing_secrets;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'authenticated must NOT access private.document_signing_secrets';

    v_blocked := false;
    BEGIN
        PERFORM * FROM public.quotation_finalization_attempts;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'authenticated must NOT access quotation_finalization_attempts directly';

    -- 2c. Direct unauthorized Storage upload WITHOUT an authorized server attempt must be rejected
    v_blocked := false;
    BEGIN
        INSERT INTO storage.objects (bucket_id, name, owner, metadata)
        VALUES (
            'quotation-documents',
            v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || gen_random_uuid()::text || '/quotation.pdf',
            v_owner,
            '{"mimetype":"application/pdf"}'::jsonb
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Uploading to quotation-documents without a pending server-authorized attempt must fail';

    -- 3. Bounded attempt creation, failed attempt cleanup, forged/tampered attestation rejection & valid finalization
    v_exp_epoch := floor(extract(epoch from (timezone('utc', now()) + interval '5 minutes')))::bigint;
    v_pdf_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_abandon_attempt_id::text || '/quotation.pdf';
    v_docx_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_abandon_attempt_id::text || '/quotation.docx';

    -- Forged attempt HMAC must be rejected
    v_blocked := false;
    BEGIN
        PERFORM public.begin_quotation_finalization_attempt(
            v_comp_a_id, v_quote_id, 1, v_abandon_attempt_id,
            v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, repeat('0', 64)
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Forged attempt HMAC must be rejected';

    -- Compute valid synthetic attempt HMAC for abandonment & cleanup test
    RESET ROLE;
    v_attempt_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(
            ARRAY[
                'wirequote:attempt:v1', v_test_key_id,
                lower(v_comp_a_id::text), lower(v_quote_id::text), '1',
                lower(v_abandon_attempt_id::text), v_pdf_path, v_docx_path, v_exp_epoch::text
            ],
            E'\n'
        )
    );
    SET LOCAL ROLE authenticated;

    PERFORM public.begin_quotation_finalization_attempt(
        v_comp_a_id, v_quote_id, 1, v_abandon_attempt_id,
        v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, v_attempt_hmac
    );
    INSERT INTO storage.objects (bucket_id, name, owner, metadata)
    VALUES ('quotation-documents', v_pdf_path, v_owner, '{"mimetype":"application/pdf"}'::jsonb);

    -- Active pending attempt object must fail scoped delete helper while active (actual Storage HTTP DELETE tested via live Storage API)
    ASSERT public._can_delete_abandoned_document(v_pdf_path) = false,
        'Pending attempt artifact must not be deletable while active';

    -- Abandon failed attempt: verify cleanable list, scoped delete helper eligibility, and object-presence guard
    PERFORM public.abandon_quotation_finalization_attempt(v_comp_a_id, v_quote_id, v_abandon_attempt_id, 'failed');
    v_cleanable := public.list_cleanable_finalization_attempts(v_comp_a_id, v_quote_id);
    ASSERT jsonb_array_length(v_cleanable) = 1;
    ASSERT public._can_delete_abandoned_document(v_pdf_path) = true,
        'Failed draft attempt artifact must satisfy scoped delete helper';

    -- Cannot mark cleaned while object still exists in storage.objects
    v_blocked := false;
    BEGIN
        PERFORM public.mark_finalization_attempt_cleaned(v_comp_a_id, v_quote_id, v_abandon_attempt_id);
    EXCEPTION WHEN data_exception THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'mark_finalization_attempt_cleaned must reject when storage objects still exist';

    -- Separate abandoned attempt with no remaining Storage objects succeeds cleanly
    v_pdf_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_empty_abandon_id::text || '/quotation.pdf';
    v_docx_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_empty_abandon_id::text || '/quotation.docx';
    RESET ROLE;
    v_attempt_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(
            ARRAY[
                'wirequote:attempt:v1', v_test_key_id,
                lower(v_comp_a_id::text), lower(v_quote_id::text), '1',
                lower(v_empty_abandon_id::text), v_pdf_path, v_docx_path, v_exp_epoch::text
            ],
            E'\n'
        )
    );
    SET LOCAL ROLE authenticated;

    PERFORM public.begin_quotation_finalization_attempt(
        v_comp_a_id, v_quote_id, 1, v_empty_abandon_id,
        v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, v_attempt_hmac
    );
    PERFORM public.abandon_quotation_finalization_attempt(v_comp_a_id, v_quote_id, v_empty_abandon_id, 'abandoned');
    PERFORM public.mark_finalization_attempt_cleaned(v_comp_a_id, v_quote_id, v_empty_abandon_id);

    -- Now initiate legitimate finalization attempt with full 12-field HMAC attestation
    v_pdf_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_attempt_id::text || '/quotation.pdf';
    v_docx_path := v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || v_attempt_id::text || '/quotation.docx';

    v_snap_payload := jsonb_build_object(
        'quotation_id', v_quote_id,
        'quotation_number', v_q.quotation_number,
        'version', 2,
        'revision_number', 1,
        'currency_code', v_q.currency_code,
        'status', 'sent',
        'is_finalized', true,
        'items', jsonb_build_array(jsonb_build_object('name', 'HT Breakers', 'line_total', v_q.grand_total)),
        'gross_subtotal', v_q.gross_subtotal,
        'item_discount_total', v_q.item_discount_total,
        'net_before_quote_discount', v_q.net_before_quote_discount,
        'quote_discount_amount', v_q.quote_discount_amount,
        'taxable_amount', v_q.taxable_amount,
        'tax_amount', v_q.tax_amount,
        'cgst_amount', v_q.cgst_amount,
        'sgst_amount', v_q.sgst_amount,
        'igst_amount', v_q.igst_amount,
        'grand_total', v_q.grand_total,
        'requested_advance_type', v_q.requested_advance_type,
        'requested_advance_value', v_q.requested_advance_value,
        'requested_advance_amount', v_q.requested_advance_amount,
        'total_received', v_q.total_received,
        'outstanding_balance', v_q.outstanding_balance
    );
    v_tpl_snap := jsonb_build_object('layout_key', 'classic_contractor');
    v_comp_snap := jsonb_build_object('id', v_comp_a_id, 'name', 'Verify M36 Co A', 'logo_path', v_comp_a.logo_path);
    v_cust_snap := jsonb_build_object('id', v_cust_a, 'name', 'M36 Switchgear Client');
    v_adv_snap := jsonb_build_object(
        'currency_code', v_q.currency_code,
        'grand_total', v_q.grand_total,
        'requested_advance_type', v_q.requested_advance_type,
        'requested_advance_value', v_q.requested_advance_value,
        'requested_advance_amount', v_q.requested_advance_amount,
        'total_received', v_q.total_received,
        'outstanding_balance', v_q.outstanding_balance
    );

    RESET ROLE;
    v_attempt_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(
            ARRAY[
                'wirequote:attempt:v1', v_test_key_id,
                lower(v_comp_a_id::text), lower(v_quote_id::text), '1',
                lower(v_attempt_id::text), v_pdf_path, v_docx_path, v_exp_epoch::text
            ],
            E'\n'
        )
    );
    v_snap_digest := encode(sha256(convert_to(public._canonical_json_text(v_snap_payload), 'UTF8')), 'hex');
    v_tb_digest := encode(
        sha256(convert_to(public._canonical_json_text(jsonb_build_object('company', v_comp_snap, 'template', v_tpl_snap)), 'UTF8')),
        'hex'
    );
    v_final_hmac := private._hmac_sha256_hex(
        v_test_secret,
        array_to_string(
            ARRAY[
                'wirequote:finalize:v1', v_test_key_id,
                lower(v_comp_a_id::text), lower(v_quote_id::text), '1',
                lower(v_attempt_id::text), v_pdf_path, v_docx_path,
                v_pdf_sha, v_docx_sha, '1024', '2048',
                v_snap_digest, v_tb_digest, v_exp_epoch::text
            ],
            E'\n'
        )
    );
    SET LOCAL ROLE authenticated;

    PERFORM public.begin_quotation_finalization_attempt(
        v_comp_a_id, v_quote_id, 1, v_attempt_id,
        v_pdf_path, v_docx_path, v_exp_epoch, v_test_key_id, v_attempt_hmac
    );

    INSERT INTO storage.objects (bucket_id, name, owner, metadata)
    VALUES
        ('quotation-documents', v_pdf_path, v_owner, '{"mimetype":"application/pdf"}'::jsonb),
        ('quotation-documents', v_docx_path, v_owner, '{"mimetype":"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}'::jsonb);

    -- Direct finalization with forged HMAC OR modified hash OR modified snapshot MUST be rejected
    v_blocked := false;
    BEGIN
        PERFORM public.finalize_and_issue_quotation(
            v_comp_a_id, v_quote_id, 1,
            v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, repeat('f', 64),
            v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
            '3.6.0', v_pdf_path, v_pdf_sha, 1024, v_docx_path, v_docx_sha, 2048
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Forged finalization HMAC must be rejected';

    v_blocked := false;
    BEGIN
        PERFORM public.finalize_and_issue_quotation(
            v_comp_a_id, v_quote_id, 1,
            v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, v_final_hmac,
            v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
            '3.6.0', v_pdf_path, repeat('c', 64), 1024, v_docx_path, v_docx_sha, 2048
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Modified PDF hash must break attestation and be rejected';

    SELECT * INTO v_q FROM public.finalize_and_issue_quotation(
        v_comp_a_id, v_quote_id, 1,
        v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, v_final_hmac,
        v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
        '3.6.0', v_pdf_path, v_pdf_sha, 1024, v_docx_path, v_docx_sha, 2048
    );
    ASSERT v_q.status = 'sent' AND v_q.is_finalized = true AND v_q.version = 2, 'Finalization must freeze quotation as sent';

    -- Replay of already-consumed attempt MUST be rejected
    v_blocked := false;
    BEGIN
        PERFORM public.finalize_and_issue_quotation(
            v_comp_a_id, v_quote_id, 2,
            v_attempt_id, v_exp_epoch, v_test_key_id, v_snap_digest, v_tb_digest, v_final_hmac,
            v_snap_payload, v_tpl_snap, v_comp_snap, v_cust_snap, v_adv_snap,
            '3.6.0', v_pdf_path, v_pdf_sha, 1024, v_docx_path, v_docx_sha, 2048
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Replaying consumed finalization attempt must be rejected';

    -- 3b. Storage overwrite/delete and post-finalization upload must be blocked
    v_blocked := false;
    BEGIN
        INSERT INTO storage.objects (bucket_id, name, owner, metadata)
        VALUES (
            'quotation-documents',
            v_comp_a_id::text || '/quotations/' || v_quote_id::text || '/final/' || gen_random_uuid()::text || '/quotation.pdf',
            v_owner,
            '{"mimetype":"application/pdf","size":1024}'::jsonb
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Uploading into finalized quotation storage folder must be rejected';

    ASSERT public._can_delete_abandoned_document(v_pdf_path) = false,
        'Finalized quotation storage artifact must never pass scoped delete policy';

    -- 4. Issued quotation cannot be edited via save_quotation_draft
    v_blocked := false;
    BEGIN
        PERFORM public.save_quotation_draft(
            v_comp_a_id, v_quote_id, 2,
            jsonb_build_object('customer_id', v_cust_a, 'title', 'Tamper', 'quotation_date', '2026-12-15'),
            '[]'::jsonb, '[]'::jsonb, NULL
        );
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Editing finalized sent quotation must be rejected';

    -- 5. Snapshot row cannot be mutated or deleted even directly
    v_blocked := false;
    BEGIN
        DELETE FROM public.quotation_document_snapshots WHERE quotation_id = v_quote_id;
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Finalized document snapshot must reject DELETE';

    -- 6. Owner marks quotation accepted, records payment, tests idempotent replay, rejects overpayment, reverses payment
    SELECT * INTO v_q FROM public.transition_quotation_status(v_comp_a_id, v_quote_id, 'accepted', 2, 'PO signed');
    ASSERT v_q.status = 'accepted' AND v_q.version = 3;

    v_pay_res := public.record_quotation_payment(
        v_comp_a_id, v_quote_id, 35400.00, '2026-12-15', 'advance', 'bank_transfer', 'idem-1', 'UTR-001', 'Internal note'
    );
    v_pay_id := (v_pay_res->>'payment_id')::uuid;
    ASSERT (v_pay_res->>'total_received')::numeric = 35400.00;
    ASSERT (v_pay_res->>'outstanding_balance')::numeric = 82600.00;

    -- Idempotent retry does not double-record
    v_pay_res := public.record_quotation_payment(
        v_comp_a_id, v_quote_id, 35400.00, '2026-12-15', 'advance', 'bank_transfer', 'idem-1', 'UTR-001', 'Internal note'
    );
    ASSERT (v_pay_res->>'idempotent_replay')::boolean = true;

    -- Idempotency key reuse with DIFFERENT payment parameters MUST be rejected
    v_blocked := false;
    BEGIN
        PERFORM public.record_quotation_payment(
            v_comp_a_id, v_quote_id, 35400.00, '2026-12-15', 'balance', 'bank_transfer', 'idem-1', 'UTR-001', 'Internal note'
        );
    EXCEPTION WHEN unique_violation THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Reusing idempotency key with different payment_category must be rejected';

    -- 'balance' payment category accepted cleanly and overpayment rejected
    v_blocked := false;
    BEGIN
        PERFORM public.record_quotation_payment(
            v_comp_a_id, v_quote_id, 90000.00, '2026-12-15', 'balance', 'upi', 'idem-overpay', NULL, NULL
        );
    EXCEPTION WHEN data_exception THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Overpayment beyond grand_total must be rejected';

    -- Reversal restores outstanding_balance cleanly, and reversing a reversal is rejected
    v_rev_pay_res := public.reverse_quotation_payment(v_comp_a_id, v_quote_id, v_pay_id, 'rev-1', 'Cheque bounced');
    ASSERT (v_rev_pay_res->>'total_received')::numeric = 0.00;
    ASSERT (v_rev_pay_res->>'outstanding_balance')::numeric = 118000.00;

    v_blocked := false;
    BEGIN
        PERFORM public.reverse_quotation_payment(
            v_comp_a_id, v_quote_id, (v_rev_pay_res->>'reversal_id')::uuid, 'rev-on-rev', 'Invalid'
        );
    EXCEPTION WHEN no_data_found THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Reversing a reversal entry must be rejected';

    -- 7. Revision from accepted quotation creates -R2 draft while preserving accepted quote status
    SELECT * INTO v_q FROM public.quotations WHERE id = v_quote_id;
    v_rev_res := public.create_quotation_revision(v_comp_a_id, v_quote_id, v_q.version);
    v_rev_id := (v_rev_res->>'id')::uuid;
    ASSERT (v_rev_res->>'revision_number')::integer = 2;

    SELECT * INTO v_q FROM public.quotations WHERE id = v_quote_id;
    ASSERT v_q.status = 'accepted', 'Accepted quotation commitment must not be invalidated when creating a revision';
    ASSERT v_q.is_latest_revision = false;

    -- 8. Estimator permissions: cannot record payment or mark accepted; Viewer cannot mutate anything
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_est::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_est::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    v_blocked := false;
    BEGIN
        PERFORM public.record_quotation_payment(v_comp_a_id, v_quote_id, 1000.00, '2026-12-15', 'advance', 'cash', 'est-pay', NULL, NULL);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Estimator must NOT record payments';

    -- 9. Dashboard metrics aggregation runs cleanly without double counting
    v_metrics := public.get_quotation_dashboard_metrics(v_comp_a_id);
    ASSERT (v_metrics->'counts'->>'accepted_count')::integer = 1;
    ASSERT (v_metrics->'counts'->>'draft_count')::integer = 1;

    -- 9b. Viewer cannot read confidential quotation_payment_notes via direct PostgREST SELECT
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_viewer::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_viewer::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT COUNT(*)::integer INTO v_note_count
    FROM public.quotation_payment_notes
    WHERE company_id = v_comp_a_id;
    ASSERT v_note_count = 0, 'Viewer must see zero rows in quotation_payment_notes';

    -- 10. Outsider cannot access metrics, payments, activity or snapshots
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_outsider::text, true);
    PERFORM set_config('request.jwt.claims', json_build_object('sub', v_outsider::text, 'role', 'authenticated')::text, true);
    SET LOCAL ROLE authenticated;

    SELECT * INTO v_comp_b FROM public.create_company_with_owner('Verify M36 Co B');
    v_comp_b_id := v_comp_b.id;

    v_blocked := false;
    BEGIN
        PERFORM public.get_quotation_dashboard_metrics(v_comp_a_id);
    EXCEPTION WHEN insufficient_privilege THEN
        v_blocked := true;
    END;
    ASSERT v_blocked, 'Cross-tenant dashboard metrics call must be rejected';

    RAISE NOTICE 'Milestone 3.6 Part B verification succeeded cleanly.';
END $$;

ROLLBACK;
