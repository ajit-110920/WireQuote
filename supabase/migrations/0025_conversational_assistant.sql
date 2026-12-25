-- ============================================================================
-- WireQuote Migration 0025: Conversational AI Assistant Persistence & Guards
-- Additive only. Does NOT modify migrations 0001-0024.
-- Private per (company_id, user_id) conversations with strict RLS,
-- idempotent turn appending, single-transaction atomic proposal execution
-- (quotation mutation + DB-derived undo/redo snapshots + execution audit in
-- ONE PostgreSQL transaction), and request-hash replay protection.
-- ============================================================================

BEGIN;

-- Ensure private schema exists (already created by earlier migrations)
CREATE SCHEMA IF NOT EXISTS private;

-- 1. Private per-user, per-company conversations
CREATE TABLE IF NOT EXISTS public.assistant_conversations (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    title text NOT NULL DEFAULT 'New Conversation'
        CHECK (pg_catalog.char_length(pg_catalog.btrim(title)) BETWEEN 1 AND 160),
    preferred_language text NOT NULL DEFAULT 'auto'
        CHECK (preferred_language IN ('auto', 'en', 'hi', 'mr', 'hinglish', 'marathi_roman')),
    active_quotation_id uuid REFERENCES public.quotations(id) ON DELETE SET NULL,
    context_state jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (pg_catalog.jsonb_typeof(context_state) = 'object'),
    context_summary text
        CHECK (context_summary IS NULL OR pg_catalog.char_length(context_summary) <= 4000),
    message_count integer NOT NULL DEFAULT 0 CHECK (message_count >= 0),
    is_archived boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT uq_assistant_conversations_owner UNIQUE (company_id, user_id, id)
);

CREATE INDEX IF NOT EXISTS idx_assistant_conversations_owner_updated
    ON public.assistant_conversations (company_id, user_id, is_archived, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_assistant_conversations_quotation
    ON public.assistant_conversations (company_id, active_quotation_id)
    WHERE active_quotation_id IS NOT NULL;

ALTER TABLE public.assistant_conversations ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.assistant_conversations FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.assistant_conversations TO authenticated;

DROP POLICY IF EXISTS assistant_conversations_select_own ON public.assistant_conversations;
CREATE POLICY assistant_conversations_select_own
    ON public.assistant_conversations
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        AND public.is_company_member(company_id)
    );

-- 2. Conversation messages (user & assistant turns)
CREATE TABLE IF NOT EXISTS public.assistant_messages (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    conversation_id uuid NOT NULL,
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content text NOT NULL CHECK (pg_catalog.char_length(content) <= 16000),
    detected_language text
        CHECK (detected_language IS NULL OR pg_catalog.char_length(detected_language) <= 32),
    structured_payload jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (pg_catalog.jsonb_typeof(structured_payload) = 'object'),
    orchestration_mode text NOT NULL DEFAULT 'deterministic'
        CHECK (orchestration_mode IN ('deterministic', 'ai_structured', 'hybrid', 'fallback_deterministic')),
    client_message_id uuid,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT fk_assistant_messages_conversation
        FOREIGN KEY (company_id, user_id, conversation_id)
        REFERENCES public.assistant_conversations (company_id, user_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assistant_messages_conv_created
    ON public.assistant_messages (company_id, user_id, conversation_id, created_at ASC);

CREATE UNIQUE INDEX IF NOT EXISTS uq_assistant_messages_client_id
    ON public.assistant_messages (company_id, user_id, conversation_id, client_message_id)
    WHERE client_message_id IS NOT NULL;

ALTER TABLE public.assistant_messages ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.assistant_messages FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.assistant_messages TO authenticated;

DROP POLICY IF EXISTS assistant_messages_select_own ON public.assistant_messages;
CREATE POLICY assistant_messages_select_own
    ON public.assistant_messages
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        AND public.is_company_member(company_id)
    );

-- 3. Structured action proposals awaiting explicit user confirmation
CREATE TABLE IF NOT EXISTS public.assistant_action_proposals (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    conversation_id uuid NOT NULL,
    company_id uuid NOT NULL,
    user_id uuid NOT NULL,
    message_id uuid REFERENCES public.assistant_messages(id) ON DELETE SET NULL,
    target_quotation_id uuid REFERENCES public.quotations(id) ON DELETE SET NULL,
    expected_quotation_version integer
        CHECK (expected_quotation_version IS NULL OR expected_quotation_version >= 1),
    action_batch jsonb NOT NULL DEFAULT '[]'::jsonb
        CHECK (pg_catalog.jsonb_typeof(action_batch) = 'array'),
    preview_summary jsonb NOT NULL DEFAULT '{}'::jsonb
        CHECK (pg_catalog.jsonb_typeof(preview_summary) = 'object'),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'applied', 'saved', 'rejected', 'expired', 'superseded', 'conflict', 'failed', 'undone')),
    applied_quotation_id uuid REFERENCES public.quotations(id) ON DELETE SET NULL,
    applied_quotation_version integer
        CHECK (applied_quotation_version IS NULL OR applied_quotation_version >= 1),
    -- Strictly server-derived inside execute_assistant_proposal_atomic; NEVER client-supplied!
    undo_snapshot jsonb
        CHECK (undo_snapshot IS NULL OR pg_catalog.jsonb_typeof(undo_snapshot) = 'object'),
    redo_snapshot jsonb
        CHECK (redo_snapshot IS NULL OR pg_catalog.jsonb_typeof(redo_snapshot) = 'object'),
    client_action_id uuid,
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    resolved_at timestamptz,
    CONSTRAINT fk_assistant_proposals_conversation
        FOREIGN KEY (company_id, user_id, conversation_id)
        REFERENCES public.assistant_conversations (company_id, user_id, id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_assistant_proposals_conv_status
    ON public.assistant_action_proposals (company_id, user_id, conversation_id, status, created_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS uq_assistant_proposals_client_action
    ON public.assistant_action_proposals (company_id, user_id, client_action_id)
    WHERE client_action_id IS NOT NULL;

ALTER TABLE public.assistant_action_proposals ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.assistant_action_proposals FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.assistant_action_proposals TO authenticated;

DROP POLICY IF EXISTS assistant_proposals_select_own ON public.assistant_action_proposals;
CREATE POLICY assistant_proposals_select_own
    ON public.assistant_action_proposals
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        AND public.is_company_member(company_id)
    );

-- 4. Immutable execution & request-hash replay-protection audit log
CREATE TABLE IF NOT EXISTS public.assistant_action_executions (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    conversation_id uuid REFERENCES public.assistant_conversations(id) ON DELETE SET NULL,
    proposal_id uuid REFERENCES public.assistant_action_proposals(id) ON DELETE SET NULL,
    client_action_id uuid NOT NULL,
    request_sha256 text NOT NULL
        CHECK (pg_catalog.char_length(request_sha256) = 64),
    action_types text[] NOT NULL DEFAULT ARRAY[]::text[],
    outcome text NOT NULL
        CHECK (outcome IN ('succeeded', 'saved', 'rejected', 'conflict', 'failed', 'undone', 'redone')),
    target_quotation_id uuid REFERENCES public.quotations(id) ON DELETE SET NULL,
    before_version integer CHECK (before_version IS NULL OR before_version >= 1),
    after_version integer CHECK (after_version IS NULL OR after_version >= 1),
    updated_grand_total numeric(14, 2),
    created_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now()),
    CONSTRAINT uq_assistant_executions_client_action UNIQUE (company_id, user_id, client_action_id)
);

CREATE INDEX IF NOT EXISTS idx_assistant_executions_owner_created
    ON public.assistant_action_executions (company_id, user_id, created_at DESC);

ALTER TABLE public.assistant_action_executions ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.assistant_action_executions FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.assistant_action_executions TO authenticated;

DROP POLICY IF EXISTS assistant_executions_select_own ON public.assistant_action_executions;
CREATE POLICY assistant_executions_select_own
    ON public.assistant_action_executions
    FOR SELECT
    TO authenticated
    USING (
        user_id = auth.uid()
        AND public.is_company_member(company_id)
    );

-- 5. Internal helper: build confidential-free quotation snapshot inside PostgreSQL
-- Strictly excludes quotation_internal_notes, material_costs, and service_costs.
CREATE OR REPLACE FUNCTION private._build_quotation_draft_snapshot(
    p_company_id uuid,
    p_quotation_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_q public.quotations;
    v_sections jsonb;
    v_items jsonb;
    v_header jsonb;
BEGIN
    SELECT * INTO v_q
    FROM public.quotations q
    WHERE q.id = p_quotation_id
      AND q.company_id = p_company_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found in active company.' USING ERRCODE = '42501';
    END IF;

    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'id', s.id,
                'title', s.title,
                'description', s.description,
                'sort_order', s.sort_order
            )
            ORDER BY s.sort_order ASC, s.id ASC
        ),
        '[]'::jsonb
    )
    INTO v_sections
    FROM public.quotation_sections s
    WHERE s.company_id = p_company_id
      AND s.quotation_id = p_quotation_id;

    SELECT COALESCE(
        pg_catalog.jsonb_agg(
            pg_catalog.jsonb_build_object(
                'id', i.id,
                'section_id', i.section_id,
                'item_type', i.item_type,
                'material_id', i.material_id,
                'service_id', i.service_id,
                'item_code', i.item_code,
                'name', i.name,
                'description', i.description,
                'hsn_sac_code', i.hsn_sac_code,
                'unit_name', i.unit_name,
                'unit_symbol', i.unit_symbol,
                'quantity', i.quantity::text,
                'unit_price', i.unit_price::text,
                'discount_type', i.discount_type,
                'discount_value', i.discount_value::text,
                'tax_treatment', i.tax_treatment,
                'gst_rate', i.gst_rate::text,
                'sort_order', i.sort_order
            )
            ORDER BY i.sort_order ASC, i.id ASC
        ),
        '[]'::jsonb
    )
    INTO v_items
    FROM public.quotation_items i
    WHERE i.company_id = p_company_id
      AND i.quotation_id = p_quotation_id;

    v_header := pg_catalog.jsonb_build_object(
        'customer_id', v_q.customer_id,
        'title', v_q.title,
        'project_name', v_q.project_name,
        'reference_number', v_q.reference_number,
        'quotation_date', v_q.quotation_date,
        'validity_date', v_q.validity_date,
        'gst_pricing_mode', v_q.gst_pricing_mode,
        'tax_mode', v_q.tax_mode,
        'place_of_supply_state', v_q.place_of_supply_state,
        'discount_type', v_q.discount_type,
        'discount_value', v_q.discount_value::text,
        'requested_advance_type', v_q.requested_advance_type,
        'requested_advance_value', v_q.requested_advance_value::text,
        'payment_terms', v_q.payment_terms,
        'terms_and_conditions', v_q.terms_and_conditions,
        'customer_notes', v_q.customer_notes
    );

    RETURN pg_catalog.jsonb_build_object(
        'header', v_header,
        'sections', v_sections,
        'items', v_items,
        'currency_code', v_q.currency_code
    );
END;
$$;

REVOKE ALL ON FUNCTION private._build_quotation_draft_snapshot(uuid, uuid) FROM PUBLIC, anon, authenticated;

-- 6. Authorized SECURITY DEFINER RPCs (strict auth.uid() + company checks)

CREATE OR REPLACE FUNCTION public.create_assistant_conversation(
    p_company_id uuid,
    p_title text DEFAULT 'New Conversation',
    p_preferred_language text DEFAULT 'auto',
    p_active_quotation_id uuid DEFAULT NULL
)
RETURNS public.assistant_conversations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_title text := pg_catalog.left(pg_catalog.btrim(COALESCE(p_title, '')), 160);
    v_lang text := COALESCE(p_preferred_language, 'auto');
    v_row public.assistant_conversations;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;
    IF p_company_id IS NULL OR NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company access denied.' USING ERRCODE = '42501';
    END IF;
    IF v_title = '' THEN
        v_title := 'New Conversation';
    END IF;
    IF v_lang NOT IN ('auto', 'en', 'hi', 'mr', 'hinglish', 'marathi_roman') THEN
        RAISE EXCEPTION 'Unsupported preferred_language.' USING ERRCODE = '22023';
    END IF;
    IF p_active_quotation_id IS NOT NULL THEN
        PERFORM 1
        FROM public.quotations q
        WHERE q.id = p_active_quotation_id
          AND q.company_id = p_company_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Referenced quotation not found in active company.' USING ERRCODE = '42501';
        END IF;
    END IF;

    INSERT INTO public.assistant_conversations (
        company_id,
        user_id,
        title,
        preferred_language,
        active_quotation_id
    )
    VALUES (
        p_company_id,
        v_user_id,
        v_title,
        v_lang,
        p_active_quotation_id
    )
    RETURNING * INTO v_row;

    RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.create_assistant_conversation(uuid, text, text, uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.create_assistant_conversation(uuid, text, text, uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.update_assistant_conversation(
    p_company_id uuid,
    p_conversation_id uuid,
    p_title text DEFAULT NULL,
    p_preferred_language text DEFAULT NULL,
    p_active_quotation_id uuid DEFAULT NULL,
    p_clear_active_quotation boolean DEFAULT false,
    p_context_state jsonb DEFAULT NULL,
    p_context_summary text DEFAULT NULL,
    p_is_archived boolean DEFAULT NULL
)
RETURNS public.assistant_conversations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_row public.assistant_conversations;
    v_title text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;
    IF p_company_id IS NULL OR NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company access denied.' USING ERRCODE = '42501';
    END IF;

    IF p_preferred_language IS NOT NULL AND p_preferred_language NOT IN ('auto', 'en', 'hi', 'mr', 'hinglish', 'marathi_roman') THEN
        RAISE EXCEPTION 'Unsupported preferred_language.' USING ERRCODE = '22023';
    END IF;

    IF p_active_quotation_id IS NOT NULL THEN
        PERFORM 1
        FROM public.quotations q
        WHERE q.id = p_active_quotation_id
          AND q.company_id = p_company_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Referenced quotation not found in active company.' USING ERRCODE = '42501';
        END IF;
    END IF;

    IF p_title IS NOT NULL THEN
        v_title := pg_catalog.left(pg_catalog.btrim(p_title), 160);
        IF v_title = '' THEN
            RAISE EXCEPTION 'Conversation title cannot be empty.' USING ERRCODE = '22023';
        END IF;
    END IF;

    UPDATE public.assistant_conversations c
    SET
        title = COALESCE(v_title, c.title),
        preferred_language = COALESCE(p_preferred_language, c.preferred_language),
        active_quotation_id = CASE
            WHEN p_clear_active_quotation THEN NULL
            WHEN p_active_quotation_id IS NOT NULL THEN p_active_quotation_id
            ELSE c.active_quotation_id
        END,
        context_state = COALESCE(p_context_state, c.context_state),
        context_summary = COALESCE(pg_catalog.left(p_context_summary, 4000), c.context_summary),
        is_archived = COALESCE(p_is_archived, c.is_archived),
        updated_at = pg_catalog.timezone('utc', now())
    WHERE c.id = p_conversation_id
      AND c.company_id = p_company_id
      AND c.user_id = v_user_id
    RETURNING * INTO v_row;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conversation not found or access denied.' USING ERRCODE = '42501';
    END IF;

    RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.update_assistant_conversation(uuid, uuid, text, text, uuid, boolean, jsonb, text, boolean) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.update_assistant_conversation(uuid, uuid, text, text, uuid, boolean, jsonb, text, boolean) TO authenticated;

CREATE OR REPLACE FUNCTION public.delete_assistant_conversation(
    p_company_id uuid,
    p_conversation_id uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_deleted integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;
    IF p_company_id IS NULL OR NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company access denied.' USING ERRCODE = '42501';
    END IF;

    DELETE FROM public.assistant_conversations c
    WHERE c.id = p_conversation_id
      AND c.company_id = p_company_id
      AND c.user_id = v_user_id;

    GET DIAGNOSTICS v_deleted = ROW_COUNT;
    RETURN v_deleted > 0;
END;
$$;

REVOKE ALL ON FUNCTION public.delete_assistant_conversation(uuid, uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.delete_assistant_conversation(uuid, uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.append_assistant_turn(
    p_company_id uuid,
    p_conversation_id uuid,
    p_user_content text,
    p_user_language text DEFAULT NULL,
    p_client_message_id uuid DEFAULT NULL,
    p_assistant_content text DEFAULT '',
    p_assistant_payload jsonb DEFAULT '{}'::jsonb,
    p_orchestration_mode text DEFAULT 'deterministic',
    p_context_state jsonb DEFAULT NULL,
    p_proposal_json jsonb DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_conv public.assistant_conversations;
    v_existing_user_msg public.assistant_messages;
    v_user_msg public.assistant_messages;
    v_assistant_msg public.assistant_messages;
    v_proposal public.assistant_action_proposals;
    v_target_qid uuid;
    v_expected_ver integer;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;
    IF p_company_id IS NULL OR NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company access denied.' USING ERRCODE = '42501';
    END IF;
    IF p_orchestration_mode NOT IN ('deterministic', 'ai_structured', 'hybrid', 'fallback_deterministic') THEN
        RAISE EXCEPTION 'Invalid orchestration_mode.' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_conv
    FROM public.assistant_conversations c
    WHERE c.id = p_conversation_id
      AND c.company_id = p_company_id
      AND c.user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Conversation not found or access denied.' USING ERRCODE = '42501';
    END IF;

    -- Idempotent retry check on client_message_id
    IF p_client_message_id IS NOT NULL THEN
        SELECT * INTO v_existing_user_msg
        FROM public.assistant_messages m
        WHERE m.company_id = p_company_id
          AND m.user_id = v_user_id
          AND m.conversation_id = p_conversation_id
          AND m.client_message_id = p_client_message_id;

        IF FOUND THEN
            SELECT * INTO v_assistant_msg
            FROM public.assistant_messages m
            WHERE m.company_id = p_company_id
              AND m.user_id = v_user_id
              AND m.conversation_id = p_conversation_id
              AND m.role = 'assistant'
              AND m.created_at >= v_existing_user_msg.created_at
            ORDER BY m.created_at ASC
            LIMIT 1;

            RETURN pg_catalog.jsonb_build_object(
                'replayed', true,
                'user_message', pg_catalog.to_jsonb(v_existing_user_msg),
                'assistant_message', CASE WHEN v_assistant_msg.id IS NOT NULL THEN pg_catalog.to_jsonb(v_assistant_msg) ELSE NULL END,
                'proposal', NULL
            );
        END IF;
    END IF;

    INSERT INTO public.assistant_messages (
        conversation_id, company_id, user_id, role, content, detected_language,
        structured_payload, orchestration_mode, client_message_id
    )
    VALUES (
        p_conversation_id, p_company_id, v_user_id, 'user',
        pg_catalog.left(COALESCE(p_user_content, ''), 16000),
        pg_catalog.left(p_user_language, 32),
        '{}'::jsonb,
        'deterministic',
        p_client_message_id
    )
    RETURNING * INTO v_user_msg;

    INSERT INTO public.assistant_messages (
        conversation_id, company_id, user_id, role, content, detected_language,
        structured_payload, orchestration_mode
    )
    VALUES (
        p_conversation_id, p_company_id, v_user_id, 'assistant',
        pg_catalog.left(COALESCE(p_assistant_content, ''), 16000),
        pg_catalog.left(p_user_language, 32),
        COALESCE(p_assistant_payload, '{}'::jsonb),
        p_orchestration_mode
    )
    RETURNING * INTO v_assistant_msg;

    IF p_proposal_json IS NOT NULL AND pg_catalog.jsonb_typeof(p_proposal_json) = 'object' THEN
        v_target_qid := NULLIF(pg_catalog.btrim(COALESCE(p_proposal_json->>'target_quotation_id', '')), '')::uuid;
        v_expected_ver := NULLIF(pg_catalog.btrim(COALESCE(p_proposal_json->>'expected_quotation_version', '')), '')::integer;

        IF v_target_qid IS NOT NULL THEN
            PERFORM 1
            FROM public.quotations q
            WHERE q.id = v_target_qid
              AND q.company_id = p_company_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Target quotation not found in active company.' USING ERRCODE = '42501';
            END IF;
        END IF;

        -- Mark older pending proposals in this conversation superseded
        UPDATE public.assistant_action_proposals
        SET status = 'superseded',
            resolved_at = pg_catalog.timezone('utc', now())
        WHERE company_id = p_company_id
          AND user_id = v_user_id
          AND conversation_id = p_conversation_id
          AND status = 'pending';

        INSERT INTO public.assistant_action_proposals (
            conversation_id, company_id, user_id, message_id,
            target_quotation_id, expected_quotation_version,
            action_batch, preview_summary, status
        )
        VALUES (
            p_conversation_id, p_company_id, v_user_id, v_assistant_msg.id,
            v_target_qid, v_expected_ver,
            COALESCE(p_proposal_json->'action_batch', '[]'::jsonb),
            COALESCE(p_proposal_json->'preview_summary', '{}'::jsonb),
            'pending'
        )
        RETURNING * INTO v_proposal;
    END IF;

    UPDATE public.assistant_conversations
    SET
        message_count = message_count + 2,
        context_state = COALESCE(p_context_state, context_state),
        updated_at = pg_catalog.timezone('utc', now())
    WHERE id = p_conversation_id
      AND company_id = p_company_id
      AND user_id = v_user_id;

    RETURN pg_catalog.jsonb_build_object(
        'replayed', false,
        'user_message', pg_catalog.to_jsonb(v_user_msg),
        'assistant_message', pg_catalog.to_jsonb(v_assistant_msg),
        'proposal', CASE WHEN v_proposal.id IS NOT NULL THEN pg_catalog.to_jsonb(v_proposal) ELSE NULL END
    );
END;
$$;

REVOKE ALL ON FUNCTION public.append_assistant_turn(uuid, uuid, text, text, uuid, text, jsonb, text, jsonb, jsonb) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.append_assistant_turn(uuid, uuid, text, text, uuid, text, jsonb, text, jsonb, jsonb) TO authenticated;

-- 7. SINGLE-TRANSACTION ATOMIC PROPOSAL EXECUTION RPC
-- Quotation mutation (save_quotation_draft), DB-derived undo/redo snapshot capture,
-- proposal state transition, and idempotent execution audit ALL execute inside ONE
-- PostgreSQL transaction. No client can supply forged undo/redo snapshots or fake
-- 'saved' outcomes.
CREATE OR REPLACE FUNCTION public.execute_assistant_proposal_atomic(
    p_company_id uuid,
    p_proposal_id uuid,
    p_client_action_id uuid,
    p_operation text,
    p_expected_quotation_version integer DEFAULT NULL,
    p_new_header jsonb DEFAULT NULL,
    p_new_sections jsonb DEFAULT NULL,
    p_new_items jsonb DEFAULT NULL,
    p_action_types text[] DEFAULT ARRAY[]::text[]
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_prop public.assistant_action_proposals;
    v_exec public.assistant_action_executions;
    v_quot public.quotations;
    v_request_sha256 text;
    v_before_ver integer;
    v_after_ver integer;
    v_expected_ver integer;
    v_undo_snapshot jsonb;
    v_redo_snapshot jsonb;
    v_saved_result jsonb;
    v_grand_total numeric(14, 2);
    v_saved_to_db boolean := false;
    v_new_status text;
    v_outcome text;
    v_restore_snap jsonb;
    v_existing_internal_notes text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;
    IF p_company_id IS NULL OR NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company access denied.' USING ERRCODE = '42501';
    END IF;
    IF p_client_action_id IS NULL THEN
        RAISE EXCEPTION 'client_action_id is required for replay protection.' USING ERRCODE = '22023';
    END IF;
    IF p_operation NOT IN ('accept', 'reject', 'undo', 'redo') THEN
        RAISE EXCEPTION 'Invalid operation.' USING ERRCODE = '22023';
    END IF;

    -- Revalidate edit permissions right at execution time (catches revoked roles)
    IF p_operation IN ('accept', 'undo', 'redo') AND NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient company permissions to modify quotations.' USING ERRCODE = '42501';
    END IF;

    -- Serialize concurrent duplicate client_action_id attempts within this transaction
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended(p_company_id::text || ':' || v_user_id::text || ':' || p_client_action_id::text, 0)
    );

    -- Compute authoritative request payload digest (prevents client_action_id reuse with different payload)
    v_request_sha256 := pg_catalog.encode(
        extensions.digest(
            pg_catalog.convert_to(
                pg_catalog.jsonb_build_object(
                    'proposal_id', p_proposal_id,
                    'operation', p_operation,
                    'expected_version', p_expected_quotation_version,
                    'header', p_new_header,
                    'sections', p_new_sections,
                    'items', p_new_items
                )::text,
                'UTF8'
            ),
            'sha256'
        ),
        'hex'
    );

    -- Replay check: same key + same digest -> idempotent return; different digest -> 23505 conflict
    SELECT * INTO v_exec
    FROM public.assistant_action_executions e
    WHERE e.company_id = p_company_id
      AND e.user_id = v_user_id
      AND e.client_action_id = p_client_action_id;

    IF FOUND THEN
        IF v_exec.request_sha256 <> v_request_sha256 THEN
            RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT: client_action_id was already used with a different request payload.'
                USING ERRCODE = '23505';
        END IF;

        SELECT status INTO v_new_status
        FROM public.assistant_action_proposals
        WHERE id = v_exec.proposal_id;

        RETURN pg_catalog.jsonb_build_object(
            'replayed', true,
            'proposal_id', v_exec.proposal_id,
            'proposal_status', COALESCE(v_new_status, 'saved'),
            'applied_quotation_id', v_exec.target_quotation_id,
            'applied_quotation_version', v_exec.after_version,
            'saved_to_database', v_exec.outcome IN ('saved', 'undone', 'redone'),
            'updated_grand_total', CASE WHEN v_exec.updated_grand_total IS NOT NULL THEN v_exec.updated_grand_total::text ELSE NULL END
        );
    END IF;

    -- Lock proposal row (prevents simultaneous Accept/Reject/Undo races on the same proposal)
    SELECT * INTO v_prop
    FROM public.assistant_action_proposals p
    WHERE p.id = p_proposal_id
      AND p.company_id = p_company_id
      AND p.user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Proposal not found or access denied.' USING ERRCODE = '42501';
    END IF;

    -- Strict state machine validation
    IF p_operation = 'reject' THEN
        IF v_prop.status <> 'pending' THEN
            RAISE EXCEPTION 'Proposal is no longer pending (current status: %).', v_prop.status USING ERRCODE = '40001';
        END IF;
        v_new_status := 'rejected';
        v_outcome := 'rejected';
        v_before_ver := v_prop.expected_quotation_version;
        v_after_ver := v_prop.expected_quotation_version;

    ELSIF p_operation = 'accept' THEN
        IF v_prop.status <> 'pending' THEN
            RAISE EXCEPTION 'Proposal is no longer pending (current status: %).', v_prop.status USING ERRCODE = '40001';
        END IF;

        IF v_prop.target_quotation_id IS NOT NULL THEN
            IF p_new_header IS NULL OR p_new_items IS NULL THEN
                RAISE EXCEPTION 'Validated header and items are required to apply quotation changes.' USING ERRCODE = '22023';
            END IF;

            SELECT * INTO v_quot
            FROM public.quotations q
            WHERE q.id = v_prop.target_quotation_id
              AND q.company_id = p_company_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Target quotation not found in active company.' USING ERRCODE = '42501';
            END IF;
            IF v_quot.status <> 'draft' THEN
                RAISE EXCEPTION 'Finalized quotations are immutable (status: %).', v_quot.status USING ERRCODE = '40001';
            END IF;

            v_before_ver := v_quot.version;
            v_expected_ver := COALESCE(p_expected_quotation_version, v_prop.expected_quotation_version);
            IF v_expected_ver IS NOT NULL AND v_quot.version <> v_expected_ver THEN
                RAISE EXCEPTION 'Quotation was modified concurrently (expected v%, current v%).', v_expected_ver, v_quot.version
                    USING ERRCODE = '40001';
            END IF;

            -- Capture authoritative BEFORE snapshot directly inside PostgreSQL (confidential-free)
            v_undo_snapshot := private._build_quotation_draft_snapshot(p_company_id, v_prop.target_quotation_id);

            -- Preserve existing confidential internal notes strictly in-DB (never stored in snapshots or returned)
            SELECT n.notes INTO v_existing_internal_notes
            FROM public.quotation_internal_notes n
            WHERE n.company_id = p_company_id
              AND n.quotation_id = v_prop.target_quotation_id;

            -- Atomically save via existing authoritative financial-integrity RPC
            v_saved_result := public.save_quotation_draft(
                p_company_id,
                v_prop.target_quotation_id,
                v_quot.version,
                p_new_header,
                COALESCE(p_new_sections, '[]'::jsonb),
                p_new_items,
                v_existing_internal_notes
            );

            v_after_ver := (v_saved_result->>'version')::integer;
            v_grand_total := (v_saved_result->>'grand_total')::numeric(14, 2);

            -- Capture authoritative AFTER snapshot directly inside PostgreSQL
            v_redo_snapshot := private._build_quotation_draft_snapshot(p_company_id, v_prop.target_quotation_id);

            v_saved_to_db := true;
            v_new_status := 'saved';
            v_outcome := 'saved';
        ELSE
            v_new_status := 'accepted';
            v_outcome := 'succeeded';
        END IF;

    ELSIF p_operation = 'undo' THEN
        IF v_prop.status NOT IN ('saved', 'applied') THEN
            RAISE EXCEPTION 'Only saved or applied proposals can be undone (current status: %).', v_prop.status USING ERRCODE = '40001';
        END IF;
        IF v_prop.target_quotation_id IS NULL OR v_prop.undo_snapshot IS NULL THEN
            RAISE EXCEPTION 'No authoritative undo snapshot available for this proposal.' USING ERRCODE = '40001';
        END IF;

        SELECT * INTO v_quot
        FROM public.quotations q
        WHERE q.id = v_prop.target_quotation_id
          AND q.company_id = p_company_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Target quotation not found in active company.' USING ERRCODE = '42501';
        END IF;
        IF v_quot.status <> 'draft' THEN
            RAISE EXCEPTION 'Finalized quotations cannot be undone (status: %).', v_quot.status USING ERRCODE = '40001';
        END IF;
        IF v_prop.applied_quotation_version IS NOT NULL AND v_quot.version <> v_prop.applied_quotation_version THEN
            RAISE EXCEPTION 'Cannot undo because quotation was modified after this change (expected v%, current v%).',
                v_prop.applied_quotation_version, v_quot.version
                USING ERRCODE = '40001';
        END IF;

        v_before_ver := v_quot.version;
        v_restore_snap := v_prop.undo_snapshot;

        -- Preserve existing confidential internal notes strictly in-DB
        SELECT n.notes INTO v_existing_internal_notes
        FROM public.quotation_internal_notes n
        WHERE n.company_id = p_company_id
          AND n.quotation_id = v_prop.target_quotation_id;

        v_saved_result := public.save_quotation_draft(
            p_company_id,
            v_prop.target_quotation_id,
            v_quot.version,
            v_restore_snap->'header',
            COALESCE(v_restore_snap->'sections', '[]'::jsonb),
            COALESCE(v_restore_snap->'items', '[]'::jsonb),
            v_existing_internal_notes
        );

        v_after_ver := (v_saved_result->>'version')::integer;
        v_grand_total := (v_saved_result->>'grand_total')::numeric(14, 2);
        v_saved_to_db := true;
        v_new_status := 'undone';
        v_outcome := 'undone';

    ELSIF p_operation = 'redo' THEN
        IF v_prop.status <> 'undone' THEN
            RAISE EXCEPTION 'Only undone proposals can be redone (current status: %).', v_prop.status USING ERRCODE = '40001';
        END IF;
        IF v_prop.target_quotation_id IS NULL OR v_prop.redo_snapshot IS NULL THEN
            RAISE EXCEPTION 'No authoritative redo snapshot available for this proposal.' USING ERRCODE = '40001';
        END IF;

        SELECT * INTO v_quot
        FROM public.quotations q
        WHERE q.id = v_prop.target_quotation_id
          AND q.company_id = p_company_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Target quotation not found in active company.' USING ERRCODE = '42501';
        END IF;
        IF v_quot.status <> 'draft' THEN
            RAISE EXCEPTION 'Finalized quotations cannot be redone (status: %).', v_quot.status USING ERRCODE = '40001';
        END IF;
        IF v_prop.applied_quotation_version IS NOT NULL AND v_quot.version <> v_prop.applied_quotation_version THEN
            RAISE EXCEPTION 'Cannot redo because quotation was modified after undo (expected v%, current v%).',
                v_prop.applied_quotation_version, v_quot.version
                USING ERRCODE = '40001';
        END IF;

        v_before_ver := v_quot.version;
        v_restore_snap := v_prop.redo_snapshot;

        -- Preserve existing confidential internal notes strictly in-DB
        SELECT n.notes INTO v_existing_internal_notes
        FROM public.quotation_internal_notes n
        WHERE n.company_id = p_company_id
          AND n.quotation_id = v_prop.target_quotation_id;

        v_saved_result := public.save_quotation_draft(
            p_company_id,
            v_prop.target_quotation_id,
            v_quot.version,
            v_restore_snap->'header',
            COALESCE(v_restore_snap->'sections', '[]'::jsonb),
            COALESCE(v_restore_snap->'items', '[]'::jsonb),
            v_existing_internal_notes
        );

        v_after_ver := (v_saved_result->>'version')::integer;
        v_grand_total := (v_saved_result->>'grand_total')::numeric(14, 2);
        v_saved_to_db := true;
        v_new_status := 'saved';
        v_outcome := 'redone';
    END IF;

    UPDATE public.assistant_action_proposals
    SET
        status = v_new_status,
        applied_quotation_id = COALESCE(v_prop.target_quotation_id, applied_quotation_id),
        applied_quotation_version = COALESCE(v_after_ver, applied_quotation_version),
        undo_snapshot = COALESCE(v_undo_snapshot, undo_snapshot),
        redo_snapshot = COALESCE(v_redo_snapshot, redo_snapshot),
        client_action_id = CASE WHEN p_operation IN ('undo', 'redo') THEN client_action_id ELSE p_client_action_id END,
        resolved_at = pg_catalog.timezone('utc', now())
    WHERE id = p_proposal_id
      AND company_id = p_company_id
      AND user_id = v_user_id;

    INSERT INTO public.assistant_action_executions (
        company_id, user_id, conversation_id, proposal_id, client_action_id,
        request_sha256, action_types, outcome, target_quotation_id,
        before_version, after_version, updated_grand_total
    )
    VALUES (
        p_company_id, v_user_id, v_prop.conversation_id, p_proposal_id, p_client_action_id,
        v_request_sha256, COALESCE(p_action_types, ARRAY[]::text[]), v_outcome,
        v_prop.target_quotation_id, v_before_ver, v_after_ver, v_grand_total
    )
    RETURNING * INTO v_exec;

    RETURN pg_catalog.jsonb_build_object(
        'replayed', false,
        'proposal_id', p_proposal_id,
        'proposal_status', v_new_status,
        'applied_quotation_id', v_prop.target_quotation_id,
        'applied_quotation_version', v_after_ver,
        'saved_to_database', v_saved_to_db,
        'updated_grand_total', CASE WHEN v_grand_total IS NOT NULL THEN v_grand_total::text ELSE NULL END
    );
END;
$$;

REVOKE ALL ON FUNCTION public.execute_assistant_proposal_atomic(uuid, uuid, uuid, text, integer, jsonb, jsonb, jsonb, text[]) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.execute_assistant_proposal_atomic(uuid, uuid, uuid, text, integer, jsonb, jsonb, jsonb, text[]) TO authenticated;

COMMIT;
