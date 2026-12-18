-- WireQuote Phase 4, Milestone 4.2 — Migration 0017:
-- Corrective compatibility fix for public.worker_record_ai_usage_complete.
-- Apply order: immediately after 0016_historical_document_intelligence.sql.
--
-- Root cause:
--   Migration 0015 defines public.ai_usage_logs.lease_expires_at AS timestamptz NOT NULL.
--   Interactive public.record_ai_usage_complete (0015) settles 'in_progress' rows by
--   setting terminal status, reserved_tokens = 0, and completed_at = pg_catalog.now()
--   without nullifying lease_expires_at. Migration 0016 mistakenly wrote
--   `lease_expires_at = NULL` inside worker_record_ai_usage_complete, causing SQLSTATE 23502.
--
-- Fix:
--   1. Preserve exact function signature and all Milestone 4.2 dual-HMAC & quota guarantees.
--   2. Align ai_usage_logs settlement UPDATE with 0015 record_ai_usage_complete (leave
--      lease_expires_at intact; release concurrency & reserved tokens via terminal status +
--      reserved_tokens = 0 + completed_at = pg_catalog.now()).
--   3. Enforce active processing status and unexpired worker lease on v_job, align
--      parameter/partial-cost validations and cost HMAC formatting with 0015, and
--      distinguish not-found (P0002), user mismatch (42501), and already-settled (40001).

BEGIN;

CREATE OR REPLACE FUNCTION public.worker_record_ai_usage_complete(
    p_job_id uuid,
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
    p_ai_key_id text,
    p_ai_attestation_hmac text,
    p_worker_key_id text,
    p_worker_attestation_hmac text
)
RETURNS public.ai_usage_logs
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_worker_uid uuid := auth.uid();
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM pg_catalog.now()))::bigint;
    v_job public.historical_processing_jobs;
    v_existing public.ai_usage_logs;
    v_cost_str text;
    v_worker_msg text;
    v_ai_msg text;
    v_updated public.ai_usage_logs;
BEGIN
    IF v_worker_uid IS NULL OR p_expires_at_epoch IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker authentication required or attestation expired.'
            USING ERRCODE = '42501';
    END IF;

    IF p_job_id IS NULL OR p_request_id IS NULL THEN
        RAISE EXCEPTION 'Job identifier and AI request identifier are required.'
            USING ERRCODE = '22023';
    END IF;

    IF p_status IS NULL
       OR p_status = 'in_progress'
       OR p_status NOT IN ('succeeded', 'failed', 'blocked', 'timed_out', 'rate_limited', 'cancelled') THEN
        RAISE EXCEPTION 'Completion status must be a terminal AI outcome.'
            USING ERRCODE = '22023';
    END IF;

    IF p_provider IS NULL OR pg_catalog.btrim(p_provider) = ''
       OR p_model IS NULL OR pg_catalog.btrim(p_model) = ''
       OR p_attempt_count IS NULL OR p_attempt_count < 1
       OR p_usage_is_partial IS NULL THEN
        RAISE EXCEPTION 'Provider, model, attempt_count, and usage_is_partial are required.'
            USING ERRCODE = '22023';
    END IF;

    IF p_usage_is_partial AND p_estimated_cost_usd IS NOT NULL THEN
        RAISE EXCEPTION 'Exact cost must not be recorded when usage metadata is partial.'
            USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.strpos(p_provider, E'\n') > 0
       OR pg_catalog.strpos(p_model, E'\n') > 0
       OR (p_error_category IS NOT NULL AND pg_catalog.strpos(p_error_category, E'\n') > 0) THEN
        RAISE EXCEPTION 'Invalid newline character in completion metadata.'
            USING ERRCODE = '22023';
    END IF;

    -- Require an active, unexpired worker job lease owned by auth.uid()
    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.claimed_by_user_id = v_worker_uid
      AND j.status = 'processing'
      AND j.lease_expires_at IS NOT NULL
      AND j.lease_expires_at > pg_catalog.now()
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active worker job lease required for delegated AI completion.'
            USING ERRCODE = '42501';
    END IF;

    v_worker_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-ai-complete:v1',
        pg_catalog.btrim(COALESCE(p_worker_key_id, '')),
        pg_catalog.lower(v_worker_uid::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(p_request_id::text),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(
        p_worker_key_id,
        v_worker_msg,
        COALESCE(p_worker_attestation_hmac, ''),
        'wirequote:worker-ai-complete:v1'
    ) THEN
        RAISE EXCEPTION 'Invalid worker AI completion attestation.'
            USING ERRCODE = '42501';
    END IF;

    v_cost_str := CASE
        WHEN p_estimated_cost_usd IS NULL THEN ''
        ELSE (pg_catalog.round(p_estimated_cost_usd, 6)::numeric(14, 6))::text
    END;

    v_ai_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-complete:v2',
        pg_catalog.btrim(COALESCE(p_ai_key_id, '')),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(v_job.requested_by::text),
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
        p_ai_key_id,
        v_ai_msg,
        COALESCE(p_ai_attestation_hmac, ''),
        'wirequote:ai-usage-complete:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI completion attestation.'
            USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_existing
    FROM public.ai_usage_logs l
    WHERE l.company_id = v_job.company_id
      AND l.request_id = p_request_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'AI usage reservation not found.'
            USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.user_id <> v_job.requested_by THEN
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

REVOKE ALL ON FUNCTION public.worker_record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.worker_record_ai_usage_complete(uuid, uuid, text, text, text, integer, integer, integer, numeric, integer, boolean, integer, text, bigint, text, text, text, text) TO authenticated;

COMMIT;
