-- WireQuote Phase 4, Milestone 4.2 — Migration 0019:
-- Security and Input Validation Hardening for Worker Heartbeat, Delegated AI Begin,
-- and Historical Extraction Review Date Normalization.
-- Apply order: after 0018_historical_hybrid_search_runtime_fix.sql.
--
-- Hardens three gaps identified in the broader SQL audit without changing signatures,
-- grants, RLS policies, or API contracts:
--   1. public.heartbeat_historical_processing_job: lock job FOR UPDATE, verify worker
--      UID + worker_id match, enforce status = 'processing' and unexpired lease
--      (lease_expires_at > now()) so expired/cancelled/settled leases cannot be revived.
--   2. public.worker_record_ai_usage_begin: enforce full 0015 record_ai_usage_begin DB
--      validations (lease 60..600s, non-negative reserved tokens, non-blank/newline-free
--      metadata, supported operation_type, explicit 23505 duplicate check).
--   3. public.save_historical_extraction_review: handle missing, NULL, and blank dates
--      consistently while rejecting malformed dates with controlled ERRCODE 22023.

BEGIN;

-- =============================================================================
-- 1. Harden public.heartbeat_historical_processing_job (exact signature preserved)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.heartbeat_historical_processing_job(
    p_job_id uuid,
    p_worker_id text,
    p_lease_seconds integer,
    p_progress_pct integer,
    p_progress_message text,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attestation_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(EXTRACT(EPOCH FROM v_now))::bigint;
    v_worker_id text := pg_catalog.btrim(COALESCE(p_worker_id, ''));
    v_msg text;
    v_job public.historical_processing_jobs;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    IF p_job_id IS NULL THEN
        RAISE EXCEPTION 'Job identifier is required.' USING ERRCODE = '22023';
    END IF;

    IF v_worker_id = '' OR pg_catalog.strpos(v_worker_id, E'\n') > 0 THEN
        RAISE EXCEPTION 'Invalid worker identifier.' USING ERRCODE = '22023';
    END IF;

    IF p_lease_seconds IS NULL OR p_lease_seconds < 30 OR p_lease_seconds > 900 THEN
        RAISE EXCEPTION 'p_lease_seconds must be between 30 and 900.' USING ERRCODE = '22023';
    END IF;

    IF p_progress_pct IS NULL OR p_progress_pct < 0 OR p_progress_pct > 100 THEN
        RAISE EXCEPTION 'p_progress_pct must be between 0 and 100.' USING ERRCODE = '22023';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-heartbeat:v1',
        pg_catalog.btrim(COALESCE(p_key_id, '')),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        v_worker_id,
        p_lease_seconds::text,
        p_progress_pct::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(
        p_key_id,
        v_msg,
        COALESCE(p_attestation_hmac, ''),
        'wirequote:worker-heartbeat:v1'
    ) THEN
        RAISE EXCEPTION 'Invalid worker heartbeat attestation.' USING ERRCODE = '42501';
    END IF;

    -- Lock target job FOR UPDATE so concurrent reaper/cancel transactions serialize cleanly
    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical processing job not found.' USING ERRCODE = '40001';
    END IF;

    IF v_job.claimed_by_user_id IS DISTINCT FROM v_user_id
       OR v_job.worker_id IS DISTINCT FROM v_worker_id THEN
        RAISE EXCEPTION 'Only the current claiming worker may renew this job lease.'
            USING ERRCODE = '42501';
    END IF;

    IF v_job.status <> 'processing' THEN
        RAISE EXCEPTION 'Cancelled, completed, queued, or failed historical jobs cannot be renewed.'
            USING ERRCODE = '40001';
    END IF;

    IF v_job.lease_expires_at IS NULL OR v_job.lease_expires_at <= v_now THEN
        RAISE EXCEPTION 'Worker lease has expired and cannot be renewed.'
            USING ERRCODE = '40001';
    END IF;

    UPDATE public.historical_processing_jobs j
    SET
        heartbeat_at = v_now,
        lease_expires_at = v_now + pg_catalog.make_interval(secs => p_lease_seconds),
        progress_pct = p_progress_pct,
        progress_message = COALESCE(NULLIF(pg_catalog.btrim(COALESCE(p_progress_message, '')), ''), j.progress_message),
        updated_at = v_now
    WHERE j.id = v_job.id
    RETURNING * INTO v_job;

    RETURN pg_catalog.to_jsonb(v_job);
END;
$$;

REVOKE ALL ON FUNCTION public.heartbeat_historical_processing_job(uuid, text, integer, integer, text, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.heartbeat_historical_processing_job(uuid, text, integer, integer, text, bigint, text, text) TO authenticated;

-- =============================================================================
-- 2. Harden public.worker_record_ai_usage_begin (exact signature preserved)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.worker_record_ai_usage_begin(
    p_job_id uuid,
    p_request_id uuid,
    p_operation_type text,
    p_provider text,
    p_model text,
    p_reserved_tokens integer,
    p_lease_seconds integer,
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
    v_settings public.company_ai_settings;
    v_period_start_utc timestamptz;
    v_next_period_start_utc timestamptz;
    v_active_concurrent integer := 0;
    v_monthly_requests integer := 0;
    v_monthly_tokens_committed bigint := 0;
    v_worker_msg text;
    v_ai_msg text;
    v_inserted public.ai_usage_logs;
BEGIN
    IF v_worker_uid IS NULL OR p_expires_at_epoch IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker authentication required or attestation expired.' USING ERRCODE = '42501';
    END IF;

    IF p_job_id IS NULL OR p_request_id IS NULL OR p_operation_type IS NULL OR p_provider IS NULL OR p_model IS NULL THEN
        RAISE EXCEPTION 'Missing AI usage attestation fields.' USING ERRCODE = '22023';
    END IF;

    IF p_operation_type NOT IN ('text_generation', 'structured_generation', 'embedding', 'smoke_test') THEN
        RAISE EXCEPTION 'Unsupported AI operation type.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.btrim(p_provider) = '' OR pg_catalog.btrim(p_model) = '' THEN
        RAISE EXCEPTION 'AI provider and model must not be blank.' USING ERRCODE = '22023';
    END IF;

    IF p_reserved_tokens IS NULL OR p_reserved_tokens < 0 THEN
        RAISE EXCEPTION 'p_reserved_tokens must be >= 0.' USING ERRCODE = '22023';
    END IF;

    IF p_lease_seconds IS NULL OR p_lease_seconds < 60 OR p_lease_seconds > 600 THEN
        RAISE EXCEPTION 'p_lease_seconds must be between 60 and 600.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.strpos(p_operation_type, E'\n') > 0
       OR pg_catalog.strpos(p_provider, E'\n') > 0
       OR pg_catalog.strpos(p_model, E'\n') > 0 THEN
        RAISE EXCEPTION 'Invalid newline character in provider/model/operation_type.' USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_worker_uid
      AND j.lease_expires_at IS NOT NULL
      AND j.lease_expires_at > pg_catalog.now()
    FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active worker job lease required for delegated AI quota reservation.' USING ERRCODE = '42501';
    END IF;

    IF NOT v_job.external_ai_authorized THEN
        RAISE EXCEPTION 'Tenant did not authorize external AI processing for this historical document.'
            USING ERRCODE = '42501';
    END IF;

    v_worker_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-ai-begin:v1',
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
        'wirequote:worker-ai-begin:v1'
    ) THEN
        RAISE EXCEPTION 'Invalid worker AI delegation attestation.' USING ERRCODE = '42501';
    END IF;

    v_ai_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:ai-usage-begin:v2',
        pg_catalog.btrim(COALESCE(p_ai_key_id, '')),
        pg_catalog.lower(v_job.company_id::text),
        pg_catalog.lower(v_job.requested_by::text),
        pg_catalog.lower(p_request_id::text),
        p_operation_type,
        p_provider,
        p_model,
        p_reserved_tokens::text,
        p_lease_seconds::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_ai_usage_attestation_hmac(
        p_ai_key_id,
        v_ai_msg,
        COALESCE(p_ai_attestation_hmac, ''),
        'wirequote:ai-usage-begin:v2'
    ) THEN
        RAISE EXCEPTION 'Invalid backend AI usage attestation signature.' USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.company_ai_settings (company_id)
    VALUES (v_job.company_id)
    ON CONFLICT (company_id) DO NOTHING;

    SELECT *
    INTO v_settings
    FROM public.company_ai_settings s
    WHERE s.company_id = v_job.company_id
    FOR UPDATE;

    PERFORM pg_catalog.set_config('wirequote.ai_usage_rpc', '1', true);

    UPDATE public.ai_usage_logs l
    SET
        status = 'timed_out',
        reserved_tokens = 0,
        usage_is_partial = true,
        error_category = COALESCE(l.error_category, 'lease_expired'),
        completed_at = COALESCE(l.completed_at, pg_catalog.now())
    WHERE l.company_id = v_job.company_id
      AND l.status = 'in_progress'
      AND l.lease_expires_at < pg_catalog.now();

    IF EXISTS (
        SELECT 1 FROM public.ai_usage_logs l
        WHERE l.company_id = v_job.company_id AND l.request_id = p_request_id
    ) THEN
        RAISE EXCEPTION 'Duplicate AI request identifier.' USING ERRCODE = '23505';
    END IF;

    IF NOT v_settings.is_ai_enabled THEN
        RAISE EXCEPTION 'AI features are currently disabled for this company.' USING ERRCODE = '42501';
    END IF;

    SELECT COUNT(*)
    INTO v_active_concurrent
    FROM public.ai_usage_logs l
    WHERE l.company_id = v_job.company_id AND l.status = 'in_progress';

    IF v_active_concurrent >= v_settings.max_concurrent_requests THEN
        RAISE EXCEPTION 'Company concurrent AI request limit (%) reached.', v_settings.max_concurrent_requests
            USING ERRCODE = '42901';
    END IF;

    SELECT bw.period_start_utc, bw.next_period_start_utc
    INTO v_period_start_utc, v_next_period_start_utc
    FROM public._company_ai_billing_window(v_job.company_id) bw;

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
    WHERE l.company_id = v_job.company_id
      AND l.created_at >= v_period_start_utc
      AND l.created_at < v_next_period_start_utc;

    IF v_monthly_requests >= v_settings.monthly_request_limit THEN
        RAISE EXCEPTION 'Monthly company AI request limit (% requests) exceeded.', v_settings.monthly_request_limit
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
        v_job.company_id,
        v_job.requested_by,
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

REVOKE ALL ON FUNCTION public.worker_record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.worker_record_ai_usage_begin(uuid, uuid, text, text, text, integer, integer, bigint, text, text, text, text) TO authenticated;

-- =============================================================================
-- 3. Harden public.save_historical_extraction_review (defensive date parsing)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.save_historical_extraction_review(
    p_company_id uuid,
    p_document_id uuid,
    p_expected_version integer,
    p_metadata jsonb,
    p_items jsonb,
    p_review_notes text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_now timestamptz := pg_catalog.timezone('utc', now());
    v_doc public.historical_documents;
    v_meta jsonb := COALESCE(p_metadata, '{}'::jsonb);
    v_date_raw text;
    v_parsed_date date;
    v_total_raw text;
    v_tax_raw text;
    v_item jsonb;
    v_idx integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to edit historical extraction review.'
            USING ERRCODE = '42501';
    END IF;

    -- Defensive date normalization: treat missing, NULL, and blank identically; reject malformed dates
    v_date_raw := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'quotation_date_normalized', '')), '');
    IF v_date_raw IS NOT NULL THEN
        IF v_date_raw !~ '^\d{4}-\d{2}-\d{2}$' THEN
            RAISE EXCEPTION 'Invalid quotation_date_normalized format; expected YYYY-MM-DD.'
                USING ERRCODE = '22023';
        END IF;
        BEGIN
            v_parsed_date := v_date_raw::date;
        EXCEPTION WHEN invalid_datetime_format OR datetime_field_overflow THEN
            RAISE EXCEPTION 'Invalid quotation_date_normalized calendar date.'
                USING ERRCODE = '22023';
        END;
    ELSE
        v_parsed_date := NULL;
    END IF;

    v_total_raw := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'quoted_total_normalized', '')), '');
    v_tax_raw := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'tax_rate_normalized', '')), '');

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version <> v_doc.version THEN
        RAISE EXCEPTION 'Historical document version mismatch; reload before saving review.'
            USING ERRCODE = '40001';
    END IF;

    IF v_doc.extraction_status <> 'completed' THEN
        RAISE EXCEPTION 'Document extraction must complete before review edits can be saved.'
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.historical_quotation_extractions e
    SET
        extraction_method = 'human_edited',
        quotation_reference_raw = COALESCE(v_meta->>'quotation_reference_raw', e.quotation_reference_raw),
        quotation_date_normalized = COALESCE(v_parsed_date, e.quotation_date_normalized),
        currency_normalized = COALESCE(NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'currency_normalized', '')), ''), e.currency_normalized),
        project_description = COALESCE(v_meta->>'project_description', e.project_description),
        quoted_total_normalized = CASE
            WHEN v_total_raw IS NOT NULL THEN v_total_raw::numeric(14, 2)
            ELSE e.quoted_total_normalized
        END,
        tax_rate_normalized = CASE
            WHEN v_tax_raw IS NOT NULL THEN v_tax_raw::numeric(5, 2)
            ELSE e.tax_rate_normalized
        END,
        payment_terms = COALESCE(v_meta->>'payment_terms', e.payment_terms),
        extraction_warnings = COALESCE(v_meta->'extraction_warnings', e.extraction_warnings),
        updated_by = v_user_id,
        updated_at = v_now
    WHERE e.company_id = p_company_id AND e.document_id = p_document_id;

    DELETE FROM public.historical_quotation_items i
    WHERE i.company_id = p_company_id AND i.document_id = p_document_id;

    FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(COALESCE(p_items, '[]'::jsonb)) LOOP
        INSERT INTO public.historical_quotation_items (
            id,
            company_id,
            document_id,
            line_index,
            item_category,
            description,
            brand,
            model_number,
            technical_specs,
            normalized_spec_tokens,
            electrical_ratings,
            quantity_raw,
            quantity_normalized,
            unit_raw,
            unit_normalized,
            unit_rate_raw,
            unit_rate_normalized,
            line_amount_raw,
            line_amount_normalized,
            currency_code,
            tax_rate_raw,
            page_number,
            table_index,
            row_index,
            source_locator,
            confidence,
            provenance,
            original_ai_snapshot,
            needs_review,
            missing_value_flags,
            is_edited,
            edited_by,
            edited_at
        )
        VALUES (
            COALESCE((NULLIF(pg_catalog.btrim(COALESCE(v_item->>'id', '')), ''))::uuid, pg_catalog.gen_random_uuid()),
            p_company_id,
            p_document_id,
            v_idx,
            COALESCE(NULLIF(pg_catalog.btrim(COALESCE(v_item->>'item_category', '')), ''), 'material'),
            pg_catalog.btrim(v_item->>'description'),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'brand', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'model_number', '')), ''),
            NULLIF(pg_catalog.btrim(COALESCE(v_item->>'technical_specs', '')), ''),
            COALESCE(
                ARRAY(SELECT pg_catalog.jsonb_array_elements_text(v_item->'normalized_spec_tokens')),
                '{}'::text[]
            ),
            COALESCE(v_item->'electrical_ratings', '{}'::jsonb),
            NULLIF(v_item->>'quantity_raw', ''),
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'quantity_normalized', '')), ''))::numeric(14, 4),
            NULLIF(v_item->>'unit_raw', ''),
            NULLIF(v_item->>'unit_normalized', ''),
            NULLIF(v_item->>'unit_rate_raw', ''),
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'unit_rate_normalized', '')), ''))::numeric(14, 2),
            NULLIF(v_item->>'line_amount_raw', ''),
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'line_amount_normalized', '')), ''))::numeric(14, 2),
            COALESCE(NULLIF(v_item->>'currency_code', ''), 'INR'),
            NULLIF(v_item->>'tax_rate_raw', ''),
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'page_number', '')), ''))::integer,
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'table_index', '')), ''))::integer,
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'row_index', '')), ''))::integer,
            NULLIF(v_item->>'source_locator', ''),
            (NULLIF(pg_catalog.btrim(COALESCE(v_item->>'confidence', '')), ''))::numeric(4, 3),
            CASE
                WHEN COALESCE((v_item->>'is_edited')::boolean, false) THEN 'human_corrected'
                ELSE COALESCE(NULLIF(v_item->>'provenance', ''), 'human_corrected')
            END,
            v_item->'original_ai_snapshot',
            COALESCE((v_item->>'needs_review')::boolean, false),
            COALESCE(v_item->'missing_value_flags', '[]'::jsonb),
            COALESCE((v_item->>'is_edited')::boolean, true),
            v_user_id,
            v_now
        );
        v_idx := v_idx + 1;
    END LOOP;

    UPDATE public.historical_documents d
    SET
        document_date = COALESCE(v_parsed_date, d.document_date),
        review_status = 'needs_correction',
        review_notes = COALESCE(p_review_notes, d.review_notes),
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    UPDATE public.historical_document_chunks c
    SET
        review_status = v_doc.review_status,
        document_date = v_doc.document_date,
        updated_at = v_now
    WHERE c.company_id = p_company_id AND c.document_id = p_document_id;

    RETURN pg_catalog.to_jsonb(v_doc);
END;
$$;

REVOKE ALL ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) TO authenticated;

COMMIT;
