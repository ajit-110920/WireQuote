-- ============================================================================
-- WireQuote Migration 0024: Intelligent Rate Suggestions Settings & Feedback
-- Additive only. Does NOT modify migrations 0001-0023.
-- ============================================================================

BEGIN;

-- 1. Optional confidential company-level rate & target margin settings (admin-only)
CREATE TABLE IF NOT EXISTS public.company_rate_settings (
    company_id uuid PRIMARY KEY REFERENCES public.companies(id) ON DELETE CASCADE,
    target_gross_margin_pct numeric(5, 2)
        CHECK (target_gross_margin_pct IS NULL OR (target_gross_margin_pct >= 0 AND target_gross_margin_pct < 100)),
    stale_evidence_days integer NOT NULL DEFAULT 365
        CHECK (stale_evidence_days BETWEEN 30 AND 1825),
    updated_by uuid REFERENCES auth.users(id),
    updated_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now())
);

ALTER TABLE public.company_rate_settings ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.company_rate_settings FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.company_rate_settings TO authenticated;

DROP POLICY IF EXISTS company_rate_settings_select_admin ON public.company_rate_settings;
CREATE POLICY company_rate_settings_select_admin
    ON public.company_rate_settings
    FOR SELECT
    TO authenticated
    USING (public.is_company_admin(company_id));

-- 2. Audit log of user rate suggestion decisions (NEVER used as rate evidence!)
CREATE TABLE IF NOT EXISTS public.rate_suggestion_feedback (
    id uuid PRIMARY KEY DEFAULT pg_catalog.gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid REFERENCES public.quotations(id) ON DELETE SET NULL,
    item_type text NOT NULL CHECK (item_type IN ('material', 'service', 'custom', 'combined')),
    catalogue_item_id uuid,
    decision text NOT NULL CHECK (decision IN ('accepted', 'modified', 'dismissed', 'manual')),
    suggested_rate numeric(14, 2) CHECK (suggested_rate IS NULL OR suggested_rate >= 0),
    chosen_rate numeric(14, 2) CHECK (chosen_rate IS NULL OR chosen_rate >= 0),
    currency_code text NOT NULL DEFAULT 'INR'
        CHECK (pg_catalog.char_length(pg_catalog.btrim(currency_code)) BETWEEN 3 AND 10),
    confidence_category text NOT NULL
        CHECK (confidence_category IN ('high', 'medium', 'low', 'insufficient_evidence')),
    evidence_count integer NOT NULL DEFAULT 0 CHECK (evidence_count >= 0),
    decided_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    decided_at timestamptz NOT NULL DEFAULT pg_catalog.timezone('utc', now())
);

CREATE INDEX IF NOT EXISTS idx_rate_feedback_company_decided
    ON public.rate_suggestion_feedback (company_id, decided_at DESC);

CREATE INDEX IF NOT EXISTS idx_rate_feedback_company_item
    ON public.rate_suggestion_feedback (company_id, item_type, catalogue_item_id);

-- Performance indexes for batch rate evidence retrieval (zero N+1)
CREATE INDEX IF NOT EXISTS idx_quotations_company_status_date_active
    ON public.quotations (company_id, status, quotation_date DESC)
    WHERE is_active = true AND is_latest_revision = true;

CREATE INDEX IF NOT EXISTS idx_quotation_items_company_mat_srv
    ON public.quotation_items (company_id, material_id, service_id);

ALTER TABLE public.rate_suggestion_feedback ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.rate_suggestion_feedback FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.rate_suggestion_feedback TO authenticated;

DROP POLICY IF EXISTS rate_feedback_select_authorized ON public.rate_suggestion_feedback;
CREATE POLICY rate_feedback_select_authorized
    ON public.rate_suggestion_feedback
    FOR SELECT
    TO authenticated
    USING (
        public.is_company_admin(company_id)
        OR (
            public.can_edit_company_quotations(company_id)
            AND decided_by = auth.uid()
        )
    );

-- 3. Admin-only RPC to upsert optional target gross margin & staleness window
CREATE OR REPLACE FUNCTION public.upsert_company_rate_settings(
    p_company_id uuid,
    p_target_gross_margin_pct numeric DEFAULT NULL,
    p_stale_evidence_days integer DEFAULT 365
)
RETURNS public.company_rate_settings
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_row public.company_rate_settings;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_company_id IS NULL OR NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may update rate settings.'
            USING ERRCODE = '42501';
    END IF;

    IF p_target_gross_margin_pct IS NOT NULL AND (p_target_gross_margin_pct < 0 OR p_target_gross_margin_pct >= 100) THEN
        RAISE EXCEPTION 'target_gross_margin_pct must be between 0 and 99.99.'
            USING ERRCODE = '22023';
    END IF;

    IF p_stale_evidence_days IS NULL OR p_stale_evidence_days < 30 OR p_stale_evidence_days > 1825 THEN
        RAISE EXCEPTION 'stale_evidence_days must be between 30 and 1825.'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.company_rate_settings (
        company_id,
        target_gross_margin_pct,
        stale_evidence_days,
        updated_by,
        updated_at
    ) VALUES (
        p_company_id,
        p_target_gross_margin_pct,
        p_stale_evidence_days,
        v_user_id,
        pg_catalog.timezone('utc', now())
    )
    ON CONFLICT (company_id) DO UPDATE SET
        target_gross_margin_pct = EXCLUDED.target_gross_margin_pct,
        stale_evidence_days = EXCLUDED.stale_evidence_days,
        updated_by = EXCLUDED.updated_by,
        updated_at = EXCLUDED.updated_at
    RETURNING * INTO v_row;

    RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.upsert_company_rate_settings(uuid, numeric, integer) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.upsert_company_rate_settings(uuid, numeric, integer) TO authenticated;

-- 4. Editor RPC to record user decision on a rate suggestion (isolated from evidence)
CREATE OR REPLACE FUNCTION public.record_rate_suggestion_feedback(
    p_company_id uuid,
    p_quotation_id uuid,
    p_item_type text,
    p_catalogue_item_id uuid,
    p_decision text,
    p_suggested_rate numeric,
    p_chosen_rate numeric,
    p_currency_code text,
    p_confidence_category text,
    p_evidence_count integer
)
RETURNS uuid
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_id uuid;
    v_curr text := pg_catalog.upper(pg_catalog.btrim(COALESCE(p_currency_code, 'INR')));
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_company_id IS NULL OR NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to record rate suggestion feedback.'
            USING ERRCODE = '42501';
    END IF;

    IF p_quotation_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM public.quotations q
        WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    ) THEN
        RAISE EXCEPTION 'Quotation does not belong to the active company.'
            USING ERRCODE = '42501';
    END IF;

    IF p_item_type NOT IN ('material', 'service', 'custom', 'combined') THEN
        RAISE EXCEPTION 'Invalid item_type.' USING ERRCODE = '22023';
    END IF;

    IF p_decision NOT IN ('accepted', 'modified', 'dismissed', 'manual') THEN
        RAISE EXCEPTION 'Invalid decision.' USING ERRCODE = '22023';
    END IF;

    IF p_confidence_category NOT IN ('high', 'medium', 'low', 'insufficient_evidence') THEN
        RAISE EXCEPTION 'Invalid confidence_category.' USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.rate_suggestion_feedback (
        company_id,
        quotation_id,
        item_type,
        catalogue_item_id,
        decision,
        suggested_rate,
        chosen_rate,
        currency_code,
        confidence_category,
        evidence_count,
        decided_by
    ) VALUES (
        p_company_id,
        p_quotation_id,
        p_item_type,
        p_catalogue_item_id,
        p_decision,
        p_suggested_rate,
        p_chosen_rate,
        v_curr,
        p_confidence_category,
        GREATEST(0, COALESCE(p_evidence_count, 0)),
        v_user_id
    )
    RETURNING id INTO v_id;

    RETURN v_id;
END;
$$;

REVOKE ALL ON FUNCTION public.record_rate_suggestion_feedback(
    uuid, uuid, text, uuid, text, numeric, numeric, text, text, integer
) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.record_rate_suggestion_feedback(
    uuid, uuid, text, uuid, text, numeric, numeric, text, text, integer
) TO authenticated;

COMMIT;
