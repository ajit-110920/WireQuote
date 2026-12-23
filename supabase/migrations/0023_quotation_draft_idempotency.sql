-- ============================================================================
-- WireQuote Migration 0023: Durable Quotation Draft Creation Idempotency
-- Additive only. Does NOT modify migrations 0001-0022 or existing 7-arg RPC.
-- ============================================================================

BEGIN;

-- 1. Company-scoped idempotency ledger for quotation draft creation requests
CREATE TABLE IF NOT EXISTS public.quotation_draft_idempotency_keys (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    client_request_id uuid NOT NULL,
    requested_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    payload_sha256 text NOT NULL,
    quotation_id uuid NOT NULL REFERENCES public.quotations(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_quotation_draft_idempotency_keys
        PRIMARY KEY (company_id, client_request_id),
    CONSTRAINT chk_quotation_draft_idem_sha256_hex
        CHECK (payload_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE INDEX IF NOT EXISTS idx_quotation_draft_idem_quotation
    ON public.quotation_draft_idempotency_keys (company_id, quotation_id);

CREATE INDEX IF NOT EXISTS idx_quotation_draft_idem_created_at
    ON public.quotation_draft_idempotency_keys (created_at);

ALTER TABLE public.quotation_draft_idempotency_keys ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_draft_idempotency_keys FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_draft_idempotency_keys TO authenticated;

DROP POLICY IF EXISTS quotation_draft_idem_select ON public.quotation_draft_idempotency_keys;
CREATE POLICY quotation_draft_idem_select
    ON public.quotation_draft_idempotency_keys
    FOR SELECT
    TO authenticated
    USING (
        public.is_company_admin(company_id)
        OR (
            public.can_edit_company_quotations(company_id)
            AND requested_by = auth.uid()
        )
    );

-- 2. Atomic, concurrency-safe idempotent wrapper around existing save_quotation_draft()
CREATE OR REPLACE FUNCTION public.save_quotation_draft_idempotent(
    p_company_id uuid,
    p_client_request_id uuid,
    p_payload_sha256 text,
    p_quotation_id uuid,
    p_expected_version integer,
    p_header jsonb,
    p_sections jsonb,
    p_items jsonb,
    p_internal_notes text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.quotation_draft_idempotency_keys;
    v_result jsonb;
    v_saved_id uuid;
    v_clean_hash text := pg_catalog.lower(pg_catalog.btrim(COALESCE(p_payload_sha256, '')));
    v_db_hash text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_company_id IS NULL OR NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to save quotation drafts for this company.'
            USING ERRCODE = '42501';
    END IF;

    IF p_client_request_id IS NULL THEN
        RAISE EXCEPTION 'client_request_id is required for idempotent draft save.'
            USING ERRCODE = '22023';
    END IF;

    IF p_payload_sha256 IS NOT NULL AND v_clean_hash !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'payload_sha256 must be a valid 64-character lowercase hex SHA-256 digest.'
            USING ERRCODE = '22023';
    END IF;

    -- Authoritative database-side payload hash (prevents forged client digests via direct PostgREST)
    v_db_hash := pg_catalog.encode(
        extensions.digest(
            pg_catalog.convert_to(
                jsonb_build_object(
                    'header', COALESCE(p_header, '{}'::jsonb),
                    'sections', COALESCE(p_sections, '[]'::jsonb),
                    'items', COALESCE(p_items, '[]'::jsonb),
                    'internal_notes', pg_catalog.btrim(COALESCE(p_internal_notes, ''))
                )::text,
                'UTF8'
            ),
            'sha256'
        ),
        'hex'
    );

    -- Serialize concurrent attempts with the same (company_id, client_request_id)
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended(
            'wq:draft_idem:' || p_company_id::text || ':' || p_client_request_id::text,
            0
        )
    );

    SELECT *
      INTO v_existing
      FROM public.quotation_draft_idempotency_keys
     WHERE company_id = p_company_id
       AND client_request_id = p_client_request_id;

    IF FOUND THEN
        -- Prevent cross-user replay of another editor's idempotency key within the same tenant
        IF v_existing.requested_by <> v_user_id THEN
            RAISE EXCEPTION 'Idempotency key belongs to another user.'
                USING ERRCODE = '42501';
        END IF;

        -- Reject reused key with modified payload using DB-computed hash (HTTP 409 Conflict)
        IF v_existing.payload_sha256 <> v_db_hash THEN
            RAISE EXCEPTION 'IDEMPOTENCY_CONFLICT: client_request_id was already used with a different quotation payload.'
                USING ERRCODE = '23505';
        END IF;

        -- Safe idempotent replay: return original quotation without allocating another number
        RETURN jsonb_build_object(
            'id', v_existing.quotation_id,
            'idempotent_replay', true
        );
    END IF;

    -- Delegate to authoritative existing save_quotation_draft (preserves 0009/0012 invariants)
    v_result := public.save_quotation_draft(
        p_company_id,
        p_quotation_id,
        p_expected_version,
        p_header,
        p_sections,
        p_items,
        p_internal_notes
    );

    v_saved_id := (v_result ->> 'id')::uuid;
    IF v_saved_id IS NULL THEN
        RAISE EXCEPTION 'save_quotation_draft did not return a quotation id.'
            USING ERRCODE = 'P0001';
    END IF;

    INSERT INTO public.quotation_draft_idempotency_keys (
        company_id,
        client_request_id,
        requested_by,
        payload_sha256,
        quotation_id
    ) VALUES (
        p_company_id,
        p_client_request_id,
        v_user_id,
        v_db_hash,
        v_saved_id
    );

    RETURN v_result || jsonb_build_object('idempotent_replay', false);
END;
$$;

REVOKE ALL ON FUNCTION public.save_quotation_draft_idempotent(
    uuid, uuid, text, uuid, integer, jsonb, jsonb, jsonb, text
) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.save_quotation_draft_idempotent(
    uuid, uuid, text, uuid, integer, jsonb, jsonb, jsonb, text
) TO authenticated;

COMMIT;
