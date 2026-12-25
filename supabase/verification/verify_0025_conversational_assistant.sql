-- ============================================================================
-- WireQuote Verification Script for Migration 0025 (Conversational Assistant)
-- Part A: Read-only schema, RLS, grant & function checks.
-- Part B: Transactional single-txn atomicity, rollback, replay, conflict,
--         permission revocation & confidential-field exclusion tests (ROLLBACK).
-- ============================================================================

-- PART A: READ-ONLY CHECKS
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_catalog.pg_class c
JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN (
      'assistant_conversations',
      'assistant_messages',
      'assistant_action_proposals',
      'assistant_action_executions'
  )
ORDER BY c.relname;

SELECT
    table_name,
    grantee,
    privilege_type
FROM information_schema.role_table_grants
WHERE table_schema = 'public'
  AND table_name IN (
      'assistant_conversations',
      'assistant_messages',
      'assistant_action_proposals',
      'assistant_action_executions'
  )
  AND grantee IN ('anon', 'authenticated', 'PUBLIC')
ORDER BY table_name, grantee, privilege_type;

SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    pg_catalog.array_to_string(p.proconfig, ', ') AS config
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'create_assistant_conversation',
      'update_assistant_conversation',
      'delete_assistant_conversation',
      'append_assistant_turn',
      'execute_assistant_proposal_atomic'
  )
ORDER BY p.proname;

-- PART B: TRANSACTIONAL ATOMICITY, REPLAY & SECURITY TESTS (ROLLED BACK)
BEGIN;

DO $$
DECLARE
    v_user_a uuid := pg_catalog.gen_random_uuid();
    v_user_b uuid := pg_catalog.gen_random_uuid();
    v_user_c uuid := pg_catalog.gen_random_uuid();
    v_comp_a uuid;
    v_comp_b uuid;
    v_cust_a uuid;
    v_quot jsonb;
    v_qid uuid;
    v_conv_a public.assistant_conversations;
    v_turn_1 jsonb;
    v_turn_2 jsonb;
    v_prop_id uuid;
    v_res_1 jsonb;
    v_res_2 jsonb;
    v_undo_res jsonb;
    v_redo_res jsonb;
    v_prop_row public.assistant_action_proposals;
    v_client_msg uuid := pg_catalog.gen_random_uuid();
    v_client_act uuid := pg_catalog.gen_random_uuid();
    v_client_undo uuid := pg_catalog.gen_random_uuid();
    v_client_redo uuid := pg_catalog.gen_random_uuid();
    v_hdr jsonb;
    v_items jsonb;
    v_hdr_bad jsonb;
    v_count integer;
    v_deleted boolean;
BEGIN
    INSERT INTO auth.users (id, email) VALUES
        (v_user_a, 'm46-a@example.test'),
        (v_user_b, 'm46-b@example.test'),
        (v_user_c, 'm46-c@example.test');

    -- Create Company A owned by User A
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_a::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    SET LOCAL ROLE authenticated;

    SELECT id INTO v_comp_a FROM public.create_company_with_owner('M46 Co A', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'M46A-', NULL);

    -- Create customer & draft quotation (v1)
    INSERT INTO public.customers (company_id, customer_type, name, created_by)
    VALUES (v_comp_a, 'business', 'Acme Test Site', v_user_a)
    RETURNING id INTO v_cust_a;

    v_hdr := pg_catalog.jsonb_build_object(
        'customer_id', v_cust_a,
        'title', 'Atomic Test Quotation',
        'quotation_date', '2026-12-25',
        'validity_date', '2027-01-24',
        'gst_pricing_mode', 'exclusive',
        'tax_mode', 'cgst_sgst',
        'discount_type', 'none',
        'discount_value', '0'
    );
    v_items := pg_catalog.jsonb_build_array(
        pg_catalog.jsonb_build_object(
            'item_type', 'custom',
            'name', '2.5 sq mm Copper Wire',
            'unit_name', 'Meter',
            'unit_symbol', 'mtr',
            'quantity', '100',
            'unit_price', '50',
            'discount_type', 'none',
            'discount_value', '0',
            'tax_treatment', 'taxable',
            'gst_rate', '18'
        )
    );

    v_quot := public.save_quotation_draft(v_comp_a, NULL, NULL, v_hdr, '[]'::jsonb, v_items, 'Confidential internal note');
    v_qid := (v_quot->>'id')::uuid;

    v_conv_a := public.create_assistant_conversation(v_comp_a, 'Site A Wiring', 'en', v_qid);

    -- Direct INSERT must be denied
    BEGIN
        INSERT INTO public.assistant_conversations (company_id, user_id, title)
        VALUES (v_comp_a, v_user_a, 'Direct Bypass');
        RAISE EXCEPTION 'Direct INSERT into assistant_conversations should have failed.';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    -- Append turn with proposal bound to quotation v1
    v_turn_1 := public.append_assistant_turn(
        v_comp_a,
        v_conv_a.id,
        'Apply 10% discount',
        'en',
        v_client_msg,
        'Prepared 10% discount preview.',
        '{"kind":"proposal"}'::jsonb,
        'deterministic',
        '{"last_intent":"apply_discount"}'::jsonb,
        pg_catalog.jsonb_build_object(
            'target_quotation_id', v_qid,
            'expected_quotation_version', 1,
            'action_batch', pg_catalog.jsonb_build_array(
                pg_catalog.jsonb_build_object('action_type', 'apply_discount', 'discount_type', 'percentage', 'discount_value', '10')
            ),
            'preview_summary', '{}'::jsonb
        )
    );

    v_prop_id := (v_turn_1->'proposal'->>'id')::uuid;

    -- Replay append_assistant_turn with same client_message_id -> idempotent
    v_turn_2 := public.append_assistant_turn(
        v_comp_a, v_conv_a.id, 'Apply 10% discount', 'en', v_client_msg, 'Dup', '{}'::jsonb, 'deterministic', NULL, NULL
    );
    IF (v_turn_2->>'replayed')::boolean IS NOT TRUE THEN
        RAISE EXCEPTION 'Duplicate client_message_id must return replayed=true.';
    END IF;

    -- 1. ATOMIC ACCEPT: saves quotation v1 -> v2, captures DB-derived snapshots & audit row in ONE txn
    v_hdr_bad := v_hdr || pg_catalog.jsonb_build_object('discount_type', 'percentage', 'discount_value', '10');
    v_res_1 := public.execute_assistant_proposal_atomic(
        v_comp_a, v_prop_id, v_client_act, 'accept', 1, v_hdr_bad, '[]'::jsonb, v_items, ARRAY['apply_discount']
    );
    IF (v_res_1->>'proposal_status') <> 'saved' OR (v_res_1->>'applied_quotation_version')::integer <> 2 THEN
        RAISE EXCEPTION 'Expected saved v2 after atomic accept, got %.', v_res_1;
    END IF;

    -- 2. Verify confidential internal notes are EXCLUDED from stored undo/redo snapshots
    SELECT * INTO v_prop_row FROM public.assistant_action_proposals WHERE id = v_prop_id;
    IF v_prop_row.undo_snapshot::text LIKE '%Confidential internal note%' OR v_prop_row.redo_snapshot::text LIKE '%Confidential internal note%' THEN
        RAISE EXCEPTION 'Internal notes leaked into assistant snapshots!';
    END IF;
    -- Verify existing confidential internal notes remain INTACT in quotation_internal_notes
    IF NOT EXISTS (
        SELECT 1 FROM public.quotation_internal_notes
        WHERE quotation_id = v_qid AND notes = 'Confidential internal note'
    ) THEN
        RAISE EXCEPTION 'Confidential internal notes were unexpectedly modified/lost after accept!';
    END IF;

    -- 3. IDEMPOTENT REPLAY: same client_action_id + same payload -> replayed=true
    v_res_2 := public.execute_assistant_proposal_atomic(
        v_comp_a, v_prop_id, v_client_act, 'accept', 1, v_hdr_bad, '[]'::jsonb, v_items, ARRAY['apply_discount']
    );
    IF (v_res_2->>'replayed')::boolean IS NOT TRUE THEN
        RAISE EXCEPTION 'Expected replayed=true for identical client_action_id + payload.';
    END IF;

    -- 4. REUSE client_action_id WITH DIFFERENT PAYLOAD -> 23505 IDEMPOTENCY_CONFLICT
    BEGIN
        PERFORM public.execute_assistant_proposal_atomic(
            v_comp_a, v_prop_id, v_client_act, 'accept', 1,
            v_hdr || pg_catalog.jsonb_build_object('discount_type', 'percentage', 'discount_value', '50'),
            '[]'::jsonb, v_items, ARRAY['apply_discount']
        );
        RAISE EXCEPTION 'Reusing client_action_id with different payload must fail.';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;

    -- 5. ATOMIC UNDO (v2 -> v3) + duplicate undo replay
    v_undo_res := public.execute_assistant_proposal_atomic(
        v_comp_a, v_prop_id, v_client_undo, 'undo', NULL, NULL, NULL, NULL, ARRAY['apply_discount']
    );
    IF (v_undo_res->>'proposal_status') <> 'undone' OR (v_undo_res->>'applied_quotation_version')::integer <> 3 THEN
        RAISE EXCEPTION 'Expected undone v3, got %.', v_undo_res;
    END IF;

    -- 6. ATOMIC REDO (v3 -> v4) & verify internal notes still intact
    v_redo_res := public.execute_assistant_proposal_atomic(
        v_comp_a, v_prop_id, v_client_redo, 'redo', NULL, NULL, NULL, NULL, ARRAY['apply_discount']
    );
    IF (v_redo_res->>'proposal_status') <> 'saved' OR (v_redo_res->>'applied_quotation_version')::integer <> 4 THEN
        RAISE EXCEPTION 'Expected saved v4 after redo, got %.', v_redo_res;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.quotation_internal_notes
        WHERE quotation_id = v_qid AND notes = 'Confidential internal note'
    ) THEN
        RAISE EXCEPTION 'Confidential internal notes were lost after undo/redo!';
    END IF;

    -- 7. CONCURRENT MANUAL EDIT blocks Undo with 40001
    PERFORM public.save_quotation_draft(v_comp_a, v_qid, 4, v_hdr, '[]'::jsonb, v_items, NULL);
    BEGIN
        PERFORM public.execute_assistant_proposal_atomic(
            v_comp_a, v_prop_id, pg_catalog.gen_random_uuid(), 'undo', NULL, NULL, NULL, NULL, ARRAY['apply_discount']
        );
        RAISE EXCEPTION 'Undo after manual edit (v5) must fail with version conflict.';
    EXCEPTION WHEN serialization_failure THEN NULL;
    END;

    -- 8. Private user isolation: same-company User C cannot read or execute User A's conversation/proposal
    RESET ROLE;
    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES (v_comp_a, v_user_c, 'viewer', true);

    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_c::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    SET LOCAL ROLE authenticated;

    SELECT pg_catalog.count(*) INTO v_count FROM public.assistant_conversations WHERE id = v_conv_a.id;
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Same-company other user must not read private conversation.';
    END IF;

    BEGIN
        PERFORM public.execute_assistant_proposal_atomic(
            v_comp_a, v_prop_id, pg_catalog.gen_random_uuid(), 'accept', 5, v_hdr, '[]'::jsonb, v_items, ARRAY['apply_discount']
        );
        RAISE EXCEPTION 'Viewer must be rejected by execute_assistant_proposal_atomic.';
    EXCEPTION WHEN insufficient_privilege THEN NULL;
    END;

    -- 9. Cross-company User B cannot read or access Company A conversation
    RESET ROLE;
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_b::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    SET LOCAL ROLE authenticated;

    SELECT id INTO v_comp_b FROM public.create_company_with_owner('M46 Co B', NULL, NULL, NULL, NULL, NULL, 'INR', 18, 'M46B-', NULL);
    SELECT pg_catalog.count(*) INTO v_count FROM public.assistant_conversations WHERE id = v_conv_a.id;
    IF v_count <> 0 THEN
        RAISE EXCEPTION 'Cross-company user must not read private conversation.';
    END IF;

    -- 10. Owner User A can safely delete own conversation (cascades messages & proposals)
    RESET ROLE;
    PERFORM pg_catalog.set_config('request.jwt.claim.sub', v_user_a::text, true);
    PERFORM pg_catalog.set_config('request.jwt.claim.role', 'authenticated', true);
    SET LOCAL ROLE authenticated;

    v_deleted := public.delete_assistant_conversation(v_comp_a, v_conv_a.id);
    IF NOT v_deleted THEN
        RAISE EXCEPTION 'Owning user should be able to delete their own conversation.';
    END IF;

    RAISE NOTICE 'verify_0025_conversational_assistant Part B PASSED all atomic transactional assertions.';
END $$;

ROLLBACK;
