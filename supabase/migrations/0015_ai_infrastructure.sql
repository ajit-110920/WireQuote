-- WireQuote Phase 4, Milestone 4.1 — Migration 0015:
-- Isolated AI Signing Secrets, Multi-Tenant AI Settings, Atomic Token Reservations,
-- Lease-Bounded Concurrency Controls, Retry Usage Accounting, and Tenant-Isolated Summary RPCs.
-- Apply order: after 0014_quotation_lifecycle_constraint_fix.sql.
-- Manual Post-Migration Requirement:
--   Configure an active 32+ char AI signing secret in private.ai_usage_signing_secrets
--   matching AI_USAGE_ATTESTATION_SECRET / AI_USAGE_ATTESTATION_KEY_ID in backend/.env.
--   Do NOT reuse QUOTATION_ATTESTATION_SECRET across signing domains.

BEGIN;

-- =============================================================================
-- 1. Isolated Private AI Usage Signing Secret Store (Zero API Access)
-- =============================================================================
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE IF NOT EXISTS private.ai_usage_signing_secrets (
    secret_version text PRIMARY KEY CHECK (char_length(btrim(secret_version)) BETWEEN 1 AND 32),
    secret_value text NOT NULL CHECK (char_length(secret_value) >= 32),
    is_active boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    rotated_at timestamptz
);

ALTER TABLE private.ai_usage_signing_secrets ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE private.ai_usage_signing_secrets FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION private._verify_ai_usage_attestation_hmac(
    p_key_id text,
    p_message text,
    p_provided_hmac text,
    p_expected_prefix text
)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_secret text;
    v_expected text;
BEGIN
    IF p_message IS NULL OR pg_catalog.split_part(p_message, E'\n', 1) <> p_expected_prefix THEN
        RETURN false;
    END IF;

    SELECT s.secret_value
    INTO v_secret
    FROM private.ai_usage_signing_secrets s
    WHERE s.secret_version = pg_catalog.btrim(COALESCE(p_key_id, ''))
      AND s.is_active = true;

    IF NOT FOUND OR pg_catalog.char_length(COALESCE(v_secret, '')) < 32 THEN
        RAISE EXCEPTION 'AI usage attestation signing key is not configured or inactive.'
            USING ERRCODE = '42501';
    END IF;

    v_expected := private._hmac_sha256_hex(v_secret, p_message);
    RETURN private._constant_time_hex_equals(v_expected, p_provided_hmac);
END;
$$;

REVOKE ALL ON FUNCTION private._verify_ai_usage_attestation_hmac(text, text, text, text) FROM PUBLIC, anon, authenticated, service_role;

-- =============================================================================
-- 2. Company AI Settings (Tenant-Scoped Limits & Enablement)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.company_ai_settings (
    company_id uuid PRIMARY KEY REFERENCES public.companies(id) ON DELETE CASCADE,
    is_ai_enabled boolean NOT NULL DEFAULT true,
    monthly_request_limit integer NOT NULL DEFAULT 500
        CHECK (monthly_request_limit BETWEEN 0 AND 1000000),
    monthly_token_limit bigint
        CHECK (monthly_token_limit IS NULL OR monthly_token_limit BETWEEN 0 AND 1000000000),
    max_concurrent_requests integer NOT NULL DEFAULT 5
        CHECK (max_concurrent_requests BETWEEN 1 AND 50),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_by uuid REFERENCES public.profiles(id)
);

DROP TRIGGER IF EXISTS trg_company_ai_settings_updated_at ON public.company_ai_settings;
CREATE TRIGGER trg_company_ai_settings_updated_at
    BEFORE UPDATE ON public.company_ai_settings
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.company_ai_settings ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.company_ai_settings FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.company_ai_settings TO authenticated;

DROP POLICY IF EXISTS company_ai_settings_select_member ON public.company_ai_settings;
CREATE POLICY company_ai_settings_select_member
    ON public.company_ai_settings
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

-- =============================================================================
-- 3. AI Usage Logs (Zero Raw Prompt/Response; Atomic Reservations & Retries)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.ai_usage_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES public.profiles(id),
    request_id uuid NOT NULL,
    operation_type text NOT NULL
        CHECK (operation_type IN ('text_generation', 'structured_generation', 'embedding', 'smoke_test')),
    provider text NOT NULL
        CHECK (char_length(btrim(provider)) BETWEEN 1 AND 40),
    model text NOT NULL
        CHECK (char_length(btrim(model)) BETWEEN 1 AND 120),
    reserved_tokens integer NOT NULL DEFAULT 0 CHECK (reserved_tokens >= 0),
    input_tokens integer CHECK (input_tokens IS NULL OR input_tokens >= 0),
    output_tokens integer CHECK (output_tokens IS NULL OR output_tokens >= 0),
    total_tokens integer CHECK (total_tokens IS NULL OR total_tokens >= 0),
    estimated_cost_usd numeric(14, 6) CHECK (estimated_cost_usd IS NULL OR estimated_cost_usd >= 0),
    attempt_count integer NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
    usage_is_partial boolean NOT NULL DEFAULT false,
    status text NOT NULL
        CHECK (status IN ('in_progress', 'succeeded', 'failed', 'blocked', 'timed_out', 'rate_limited', 'cancelled')),
    duration_ms integer CHECK (duration_ms IS NULL OR duration_ms >= 0),
    error_category text CHECK (error_category IS NULL OR char_length(btrim(error_category)) BETWEEN 1 AND 64),
    lease_expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    completed_at timestamptz,
    CONSTRAINT uq_ai_usage_logs_company_request UNIQUE (company_id, request_id)
);

CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_company_created
    ON public.ai_usage_logs (company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_company_status_lease
    ON public.ai_usage_logs (company_id, status, lease_expires_at);

CREATE INDEX IF NOT EXISTS idx_ai_usage_logs_user_created
    ON public.ai_usage_logs (user_id, created_at DESC);

ALTER TABLE public.ai_usage_logs ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.ai_usage_logs FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.ai_usage_logs TO authenticated;

DROP POLICY IF EXISTS ai_usage_logs_select_member ON public.ai_usage_logs;
CREATE POLICY ai_usage_logs_select_member
    ON public.ai_usage_logs
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

CREATE OR REPLACE FUNCTION public.guard_ai_usage_log_mutations()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Deleting ai_usage_logs is forbidden.'
            USING ERRCODE = '42501';
    END IF;
    IF pg_catalog.current_setting('wirequote.ai_usage_rpc', true) IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION 'Direct mutations to ai_usage_logs are forbidden.'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_ai_usage_log_mutations ON public.ai_usage_logs;
CREATE TRIGGER trg_guard_ai_usage_log_mutations
    BEFORE INSERT OR UPDATE OR DELETE ON public.ai_usage_logs
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_ai_usage_log_mutations();

-- =============================================================================
-- 4. Trusted Attested Usage Accounting, Token Reservation & Quota RPCs
-- =============================================================================
CREATE OR REPLACE FUNCTION public._company_ai_billing_window(p_company_id uuid)
RETURNS TABLE (
    period_start_date date,
    period_start_utc timestamptz,
    next_period_start_utc timestamptz
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_tz text;
    v_biz_today date;
    v_month_start date;
BEGIN
    SELECT COALESCE(c.timezone, 'Asia/Kolkata')
    INTO v_tz
    FROM public.companies c
    WHERE c.id = p_company_id;

    v_tz := COALESCE(v_tz, 'Asia/Kolkata');
    v_biz_today := public.get_company_business_date(p_company_id);
    v_month_start := pg_catalog.date_trunc('month', v_biz_today)::date;

    period_start_date := v_month_start;
    period_start_utc := (v_month_start::timestamp AT TIME ZONE v_tz);
    next_period_start_utc := ((v_month_start + INTERVAL '1 month')::timestamp AT TIME ZONE v_tz);
    RETURN NEXT;
END;
$$;

REVOKE ALL ON FUNCTION public._company_ai_billing_window(uuid) FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.upsert_company_ai_settings(
    p_company_id uuid,
    p_is_ai_enabled boolean,
    p_monthly_request_limit integer,
    p_monthly_token_limit bigint,
    p_max_concurrent_requests integer
)
RETURNS public.company_ai_settings
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_row public.company_ai_settings;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may update AI settings.'
            USING ERRCODE = '42501';
    END IF;

    IF p_is_ai_enabled IS NULL OR p_monthly_request_limit IS NULL OR p_max_concurrent_requests IS NULL THEN
        RAISE EXCEPTION 'is_ai_enabled, monthly_request_limit, and max_concurrent_requests are required.'
            USING ERRCODE = '22023';
    END IF;

    IF p_monthly_request_limit < 0 OR p_monthly_request_limit > 1000000 THEN
        RAISE EXCEPTION 'monthly_request_limit must be between 0 and 1000000.'
            USING ERRCODE = '22023';
    END IF;

    IF p_monthly_token_limit IS NOT NULL AND (p_monthly_token_limit < 0 OR p_monthly_token_limit > 1000000000) THEN
        RAISE EXCEPTION 'monthly_token_limit must be between 0 and 1000000000.'
            USING ERRCODE = '22023';
    END IF;

    IF p_max_concurrent_requests < 1 OR p_max_concurrent_requests > 50 THEN
        RAISE EXCEPTION 'max_concurrent_requests must be between 1 and 50.'
            USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.company_ai_settings (
        company_id,
        is_ai_enabled,
        monthly_request_limit,
        monthly_token_limit,
        max_concurrent_requests,
        updated_by
    )
    VALUES (
        p_company_id,
        p_is_ai_enabled,
        p_monthly_request_limit,
        p_monthly_token_limit,
        p_max_concurrent_requests,
        v_user_id
    )
    ON CONFLICT (company_id) DO UPDATE
    SET
        is_ai_enabled = EXCLUDED.is_ai_enabled,
        monthly_request_limit = EXCLUDED.monthly_request_limit,
        monthly_token_limit = EXCLUDED.monthly_token_limit,
        max_concurrent_requests = EXCLUDED.max_concurrent_requests,
        updated_by = v_user_id
    RETURNING * INTO v_row;

    RETURN v_row;
END;
$$;

REVOKE ALL ON FUNCTION public.upsert_company_ai_settings(uuid, boolean, integer, bigint, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.upsert_company_ai_settings(uuid, boolean, integer, bigint, integer) TO authenticated;

CREATE OR REPLACE FUNCTION public.get_company_ai_usage_summary(p_company_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_settings public.company_ai_settings;
    v_period_start_date date;
    v_period_start_utc timestamptz;
    v_next_period_start_utc timestamptz;
    v_requests_used bigint;
    v_succeeded_count bigint;
    v_failed_count bigint;
    v_active_concurrent bigint;
    v_reserved_tokens bigint;
    v_input_tokens bigint;
    v_output_tokens bigint;
    v_total_tokens bigint;
    v_partial_usage_count bigint;
    v_estimated_cost numeric(14, 6);
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Access denied for this company.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_settings
    FROM public.company_ai_settings
    WHERE company_id = p_company_id;

    IF NOT FOUND THEN
        v_settings.company_id := p_company_id;
        v_settings.is_ai_enabled := true;
        v_settings.monthly_request_limit := 500;
        v_settings.monthly_token_limit := 2000000;
        v_settings.max_concurrent_requests := 5;
        v_settings.updated_at := timezone('utc', now());
    END IF;

    SELECT bw.period_start_date, bw.period_start_utc, bw.next_period_start_utc
    INTO v_period_start_date, v_period_start_utc, v_next_period_start_utc
    FROM public._company_ai_billing_window(p_company_id) bw;

    SELECT
        COUNT(*) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc AND l.status IN ('in_progress', 'succeeded')),
        COUNT(*) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc AND l.status = 'succeeded'),
        COUNT(*) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc AND l.status IN ('failed', 'blocked', 'timed_out', 'rate_limited', 'cancelled')),
        COUNT(*) FILTER (WHERE l.status = 'in_progress' AND l.lease_expires_at >= pg_catalog.now()),
        COALESCE(SUM(l.reserved_tokens) FILTER (WHERE l.status = 'in_progress' AND l.lease_expires_at >= pg_catalog.now()), 0),
        COALESCE(SUM(COALESCE(l.input_tokens, 0)) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc), 0),
        COALESCE(SUM(COALESCE(l.output_tokens, 0)) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc), 0),
        COALESCE(SUM(COALESCE(l.total_tokens, COALESCE(l.input_tokens, 0) + COALESCE(l.output_tokens, 0))) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc), 0),
        COUNT(*) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc AND l.usage_is_partial = true),
        SUM(l.estimated_cost_usd) FILTER (WHERE l.created_at >= v_period_start_utc AND l.created_at < v_next_period_start_utc)
    INTO
        v_requests_used,
        v_succeeded_count,
        v_failed_count,
        v_active_concurrent,
        v_reserved_tokens,
        v_input_tokens,
        v_output_tokens,
        v_total_tokens,
        v_partial_usage_count,
        v_estimated_cost
    FROM public.ai_usage_logs l
    WHERE l.company_id = p_company_id;

    RETURN jsonb_build_object(
        'settings', jsonb_build_object(
            'company_id', v_settings.company_id,
            'is_ai_enabled', v_settings.is_ai_enabled,
            'monthly_request_limit', v_settings.monthly_request_limit,
            'monthly_token_limit', v_settings.monthly_token_limit,
            'max_concurrent_requests', v_settings.max_concurrent_requests,
            'updated_at', v_settings.updated_at
        ),
        'summary', jsonb_build_object(
            'billing_period_start', v_period_start_date,
            'requests_used', v_requests_used,
            'succeeded_count', v_succeeded_count,
            'failed_count', v_failed_count,
            'active_concurrent_requests', v_active_concurrent,
            'reserved_tokens', v_reserved_tokens,
            'input_tokens', v_input_tokens,
            'output_tokens', v_output_tokens,
            'total_tokens', v_total_tokens,
            'partial_usage_count', v_partial_usage_count,
            'estimated_cost_usd', v_estimated_cost
        )
    );
END;
$$;

REVOKE ALL ON FUNCTION public.get_company_ai_usage_summary(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_company_ai_usage_summary(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.record_ai_usage_begin(
    p_company_id uuid,
    p_request_id uuid,
    p_operation_type text,
    p_provider text,
    p_model text,
    p_reserved_tokens integer,
    p_lease_seconds integer,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS public.ai_usage_logs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_role text;
    v_msg text;
    v_settings public.company_ai_settings;
    v_period_start_utc timestamptz;
    v_next_period_start_utc timestamptz;
    v_active_concurrent integer;
    v_monthly_requests bigint;
    v_monthly_tokens_committed bigint;
    v_inserted public.ai_usage_logs;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    SELECT cm.role
    INTO v_role
    FROM public.company_members cm
    WHERE cm.company_id = p_company_id
      AND cm.user_id = v_user_id
      AND cm.is_active = true;

    IF v_role IS NULL OR v_role NOT IN ('owner', 'admin', 'estimator') THEN
        RAISE EXCEPTION 'Insufficient permissions to invoke company AI operations.'
            USING ERRCODE = '42501';
    END IF;

    IF p_request_id IS NULL OR p_operation_type IS NULL OR p_provider IS NULL OR p_model IS NULL THEN
        RAISE EXCEPTION 'Missing AI usage attestation fields.' USING ERRCODE = '22023';
    END IF;

    IF p_reserved_tokens IS NULL OR p_reserved_tokens < 0 THEN
        RAISE EXCEPTION 'p_reserved_tokens must be >= 0.' USING ERRCODE = '22023';
    END IF;

    IF p_lease_seconds IS NULL OR p_lease_seconds < 60 OR p_lease_seconds > 600 THEN
        RAISE EXCEPTION 'p_lease_seconds must be between 60 and 600.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.strpos(p_provider, E'\n') > 0 OR pg_catalog.strpos(p_model, E'\n') > 0 THEN
        RAISE EXCEPTION 'Invalid newline character in provider/model.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch IS NULL OR p_expires_at_epoch < pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()))::bigint THEN
        RAISE EXCEPTION 'AI usage attestation has expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-begin:v2',
        pg_catalog.btrim(COALESCE(p_key_id, '')),
        pg_catalog.lower(p_company_id::text),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_request_id::text),
        p_operation_type,
        p_provider,
        p_model,
        p_reserved_tokens::text,
        p_lease_seconds::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_ai_usage_attestation_hmac(
        p_key_id,
        v_msg,
        COALESCE(p_attestation_hmac, ''),
        'wirequote:ai-usage-begin:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI usage attestation signature.'
            USING ERRCODE = '42501';
    END IF;

    -- Ensure company_ai_settings row exists and lock FOR UPDATE to serialize concurrent quota checks
    INSERT INTO public.company_ai_settings (company_id)
    VALUES (p_company_id)
    ON CONFLICT (company_id) DO NOTHING;

    SELECT *
    INTO v_settings
    FROM public.company_ai_settings s
    WHERE s.company_id = p_company_id
    FOR UPDATE;

    -- Serialize concurrent completion & reap expired in-flight leases cleanly (releasing reserved tokens)
    PERFORM pg_catalog.set_config('wirequote.ai_usage_rpc', '1', true);

    UPDATE public.ai_usage_logs l
    SET
        status = 'timed_out',
        reserved_tokens = 0,
        usage_is_partial = true,
        error_category = COALESCE(l.error_category, 'lease_expired'),
        completed_at = COALESCE(l.completed_at, pg_catalog.now())
    WHERE l.company_id = p_company_id
      AND l.status = 'in_progress'
      AND l.lease_expires_at < pg_catalog.now();

    IF EXISTS (
        SELECT 1 FROM public.ai_usage_logs l
        WHERE l.company_id = p_company_id AND l.request_id = p_request_id
    ) THEN
        RAISE EXCEPTION 'Duplicate AI request identifier.' USING ERRCODE = '23505';
    END IF;

    IF NOT v_settings.is_ai_enabled THEN
        RAISE EXCEPTION 'AI features are currently disabled for this company.'
            USING ERRCODE = '42501';
    END IF;

    SELECT COUNT(*)
    INTO v_active_concurrent
    FROM public.ai_usage_logs l
    WHERE l.company_id = p_company_id
      AND l.status = 'in_progress';

    IF v_active_concurrent >= v_settings.max_concurrent_requests THEN
        RAISE EXCEPTION 'Company concurrent AI request limit (%) reached. Please retry shortly.',
            v_settings.max_concurrent_requests
            USING ERRCODE = '42901';
    END IF;

    SELECT bw.period_start_utc, bw.next_period_start_utc
    INTO v_period_start_utc, v_next_period_start_utc
    FROM public._company_ai_billing_window(p_company_id) bw;

    -- Committed monthly tokens = actual consumed tokens for settled logs + reserved tokens for active leases
    SELECT
        COUNT(*) FILTER (WHERE l.status IN ('in_progress', 'succeeded')),
        COALESCE(
            SUM(
                CASE
                    WHEN l.status = 'in_progress' THEN l.reserved_tokens
                    ELSE COALESCE(l.total_tokens, COALESCE(l.input_tokens, 0) + COALESCE(l.output_tokens, 0))
                END
            ),
            0
        )
    INTO v_monthly_requests, v_monthly_tokens_committed
    FROM public.ai_usage_logs l
    WHERE l.company_id = p_company_id
      AND l.created_at >= v_period_start_utc
      AND l.created_at < v_next_period_start_utc;

    IF v_monthly_requests >= v_settings.monthly_request_limit THEN
        RAISE EXCEPTION 'Monthly company AI request limit (% requests) exceeded.',
            v_settings.monthly_request_limit
            USING ERRCODE = '42901';
    END IF;

    IF v_settings.monthly_token_limit IS NOT NULL
       AND (v_monthly_tokens_committed + p_reserved_tokens) > v_settings.monthly_token_limit THEN
        RAISE EXCEPTION 'Monthly company AI token quota (% tokens, committed + reserved) exceeded.',
            v_settings.monthly_token_limit
            USING ERRCODE = '42901';
    END IF;

    INSERT INTO public.ai_usage_logs (
        company_id,
        user_id,
        request_id,
        operation_type,
        provider,
        model,
        reserved_tokens,
        status,
        lease_expires_at
    )
    VALUES (
        p_company_id,
        v_user_id,
        p_request_id,
        p_operation_type,
        pg_catalog.btrim(p_provider),
        pg_catalog.btrim(p_model),
        p_reserved_tokens,
        'in_progress',
        pg_catalog.now() + pg_catalog.make_interval(secs => p_lease_seconds)
    )
    RETURNING * INTO v_inserted;

    RETURN v_inserted;
END;
$$;

REVOKE ALL ON FUNCTION public.record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.record_ai_usage_complete(
    p_company_id uuid,
    p_request_id uuid,
    p_status text,
    p_provider text,
    p_model text,
    p_input_tokens integer,
    p_output_tokens integer,
    p_total_tokens integer,
    p_estimated_cost_usd numeric,
    p_attempt_count integer,
    p_usage_is_partial boolean,
    p_duration_ms integer,
    p_error_category text,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS public.ai_usage_logs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.ai_usage_logs;
    v_cost_str text;
    v_msg text;
    v_updated public.ai_usage_logs;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Access denied for this company.' USING ERRCODE = '42501';
    END IF;

    IF p_status IS NULL OR p_status = 'in_progress' THEN
        RAISE EXCEPTION 'Completion status must be a terminal AI outcome.' USING ERRCODE = '22023';
    END IF;

    IF p_provider IS NULL OR p_model IS NULL OR p_attempt_count IS NULL OR p_attempt_count < 1 OR p_usage_is_partial IS NULL THEN
        RAISE EXCEPTION 'Provider, model, attempt_count, and usage_is_partial are required.' USING ERRCODE = '22023';
    END IF;

    IF p_usage_is_partial AND p_estimated_cost_usd IS NOT NULL THEN
        RAISE EXCEPTION 'Exact cost must not be recorded when usage metadata is partial.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.strpos(p_provider, E'\n') > 0
       OR pg_catalog.strpos(p_model, E'\n') > 0
       OR (p_error_category IS NOT NULL AND pg_catalog.strpos(p_error_category, E'\n') > 0) THEN
        RAISE EXCEPTION 'Invalid newline character in completion metadata.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch IS NULL OR p_expires_at_epoch < pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()))::bigint THEN
        RAISE EXCEPTION 'AI usage completion attestation has expired.' USING ERRCODE = '42501';
    END IF;

    v_cost_str := CASE
        WHEN p_estimated_cost_usd IS NULL THEN ''
        ELSE (pg_catalog.round(p_estimated_cost_usd, 6)::numeric(14, 6))::text
    END;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-complete:v2',
        pg_catalog.btrim(COALESCE(p_key_id, '')),
        pg_catalog.lower(p_company_id::text),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_request_id::text),
        p_status,
        p_provider,
        p_model,
        COALESCE(p_input_tokens::text, ''),
        COALESCE(p_output_tokens::text, ''),
        COALESCE(p_total_tokens::text, ''),
        v_cost_str,
        p_attempt_count::text,
        CASE WHEN p_usage_is_partial THEN 'true' ELSE 'false' END,
        COALESCE(p_duration_ms::text, ''),
        COALESCE(p_error_category, ''),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_ai_usage_attestation_hmac(
        p_key_id,
        v_msg,
        COALESCE(p_attestation_hmac, ''),
        'wirequote:ai-usage-complete:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI usage completion signature.'
            USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_existing
    FROM public.ai_usage_logs l
    WHERE l.company_id = p_company_id
      AND l.request_id = p_request_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'AI usage reservation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.user_id <> v_user_id THEN
        RAISE EXCEPTION 'Cannot complete an AI usage reservation created by another user.'
            USING ERRCODE = '42501';
    END IF;

    IF v_existing.status <> 'in_progress' THEN
        RAISE EXCEPTION 'AI usage record has already been completed and cannot be duplicated or overwritten.'
            USING ERRCODE = '40001';
    END IF;

    PERFORM pg_catalog.set_config('wirequote.ai_usage_rpc', '1', true);

    UPDATE public.ai_usage_logs l
    SET
        status = p_status,
        provider = pg_catalog.btrim(p_provider),
        model = pg_catalog.btrim(p_model),
        reserved_tokens = 0,
        input_tokens = p_input_tokens,
        output_tokens = p_output_tokens,
        total_tokens = p_total_tokens,
        estimated_cost_usd = p_estimated_cost_usd,
        attempt_count = p_attempt_count,
        usage_is_partial = p_usage_is_partial,
        duration_ms = p_duration_ms,
        error_category = NULLIF(pg_catalog.btrim(COALESCE(p_error_category, '')), ''),
        completed_at = pg_catalog.now()
    WHERE l.id = v_existing.id
    RETURNING * INTO v_updated;

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text) TO authenticated;

COMMIT;
