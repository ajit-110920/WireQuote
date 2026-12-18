-- WireQuote Phase 4, Milestone 4.2 — Migration 0021:
-- Invalidate outdated historical chunks and embeddings upon review edits and
-- support edited-state indexing_only worker claims without overwriting human edits.
-- Apply order: after 0020_historical_chunk_item_fk_set_null_fix.sql.

BEGIN;

-- =============================================================================
-- 1. Invalidate outdated chunks/embeddings & guard active jobs on review save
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
    v_item jsonb;
    v_idx integer := 0;
    v_meta jsonb := COALESCE(p_metadata, '{}'::jsonb);
    v_raw_date text;
    v_parsed_date date := NULL;
    v_total_raw text;
    v_tax_raw text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to edit historical extraction review.'
            USING ERRCODE = '42501';
    END IF;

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

    IF EXISTS (
        SELECT 1
        FROM public.historical_processing_jobs j
        WHERE j.company_id = p_company_id
          AND j.document_id = p_document_id
          AND (
              j.status = 'queued'
              OR (j.status = 'processing' AND j.stage = 'indexing_only')
          )
    ) THEN
        RAISE EXCEPTION 'Cannot save extraction edits while a processing or re-indexing job is active or queued.'
            USING ERRCODE = '40001';
    END IF;

    v_raw_date := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'quotation_date_normalized', '')), '');
    IF v_raw_date IS NOT NULL THEN
        IF v_raw_date !~ '^\d{4}-\d{2}-\d{2}$' THEN
            RAISE EXCEPTION 'Invalid quotation_date_normalized format; expected YYYY-MM-DD.'
                USING ERRCODE = '22023';
        END IF;
        BEGIN
            v_parsed_date := pg_catalog.to_date(v_raw_date, 'YYYY-MM-DD');
        EXCEPTION WHEN OTHERS THEN
            RAISE EXCEPTION 'Invalid calendar date for quotation_date_normalized.'
                USING ERRCODE = '22023';
        END;
        IF pg_catalog.to_char(v_parsed_date, 'YYYY-MM-DD') <> v_raw_date THEN
            RAISE EXCEPTION 'Invalid calendar date for quotation_date_normalized.'
                USING ERRCODE = '22023';
        END IF;
    END IF;

    v_total_raw := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'quoted_total_normalized', '')), '');
    v_tax_raw := NULLIF(pg_catalog.btrim(COALESCE(v_meta->>'tax_rate_normalized', '')), '');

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

    -- Delete outdated chunks first (cascades to historical_chunk_embeddings) so
    -- edited rates/terms never compete with stale indexed evidence in search.
    DELETE FROM public.historical_document_chunks c
    WHERE c.company_id = p_company_id AND c.document_id = p_document_id;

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
        indexing_status = 'pending',
        review_notes = COALESCE(p_review_notes, d.review_notes),
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    RETURN pg_catalog.to_jsonb(v_doc);
END;
$$;

REVOKE ALL ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_historical_extraction_review(uuid, uuid, integer, jsonb, jsonb, text) TO authenticated;

-- =============================================================================
-- 2. Invalidate stale chunks during worker extraction persistence too
-- =============================================================================
CREATE OR REPLACE FUNCTION public.persist_historical_extraction_result(
    p_job_id uuid,
    p_worker_id text,
    p_page_count integer,
    p_ocr_used boolean,
    p_ocr_status text,
    p_extraction_confidence numeric,
    p_extraction jsonb,
    p_items jsonb,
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
    v_msg text;
    v_job public.historical_processing_jobs;
    v_item jsonb;
    v_idx integer := 0;
    v_inserted_items jsonb := '[]'::jsonb;
    v_row public.historical_quotation_items;
BEGIN
    IF v_user_id IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation invalid or expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-extract:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.lower(p_job_id::text),
        pg_catalog.btrim(p_worker_id),
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-extract:v1') THEN
        RAISE EXCEPTION 'Invalid worker extraction attestation.' USING ERRCODE = '42501';
    END IF;

    SELECT *
    INTO v_job
    FROM public.historical_processing_jobs j
    WHERE j.id = p_job_id
      AND j.status = 'processing'
      AND j.claimed_by_user_id = v_user_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Worker job lease lost or cancelled.' USING ERRCODE = '40001';
    END IF;

    INSERT INTO public.historical_quotation_extractions (
        document_id,
        company_id,
        extraction_method,
        quotation_reference_raw,
        quotation_date_raw,
        quotation_date_normalized,
        currency_raw,
        currency_normalized,
        project_description,
        customer_summary_redacted,
        quoted_total_raw,
        quoted_total_normalized,
        tax_info_raw,
        tax_rate_normalized,
        discounts_raw,
        requested_advance_raw,
        requested_advance_normalized,
        payment_terms,
        commercial_terms,
        source_locators,
        extraction_warnings,
        raw_extracted_payload,
        financial_inconsistency_flagged,
        financial_inconsistency_details,
        extracted_at,
        updated_at
    )
    VALUES (
        v_job.document_id,
        v_job.company_id,
        COALESCE(NULLIF(p_extraction->>'extraction_method', ''), 'deterministic'),
        NULLIF(p_extraction->>'quotation_reference_raw', ''),
        NULLIF(p_extraction->>'quotation_date_raw', ''),
        (NULLIF(p_extraction->>'quotation_date_normalized', ''))::date,
        NULLIF(p_extraction->>'currency_raw', ''),
        NULLIF(p_extraction->>'currency_normalized', ''),
        NULLIF(p_extraction->>'project_description', ''),
        NULLIF(p_extraction->>'customer_summary_redacted', ''),
        NULLIF(p_extraction->>'quoted_total_raw', ''),
        (NULLIF(p_extraction->>'quoted_total_normalized', ''))::numeric(14, 2),
        NULLIF(p_extraction->>'tax_info_raw', ''),
        (NULLIF(p_extraction->>'tax_rate_normalized', ''))::numeric(5, 2),
        NULLIF(p_extraction->>'discounts_raw', ''),
        NULLIF(p_extraction->>'requested_advance_raw', ''),
        (NULLIF(p_extraction->>'requested_advance_normalized', ''))::numeric(14, 2),
        NULLIF(p_extraction->>'payment_terms', ''),
        COALESCE(p_extraction->'commercial_terms', '[]'::jsonb),
        COALESCE(p_extraction->'source_locators', '{}'::jsonb),
        COALESCE(p_extraction->'extraction_warnings', '[]'::jsonb),
        COALESCE(p_extraction->'raw_extracted_payload', '{}'::jsonb),
        COALESCE((p_extraction->>'financial_inconsistency_flagged')::boolean, false),
        NULLIF(p_extraction->>'financial_inconsistency_details', ''),
        v_now,
        v_now
    )
    ON CONFLICT (document_id) DO UPDATE SET
        extraction_method = EXCLUDED.extraction_method,
        quotation_reference_raw = EXCLUDED.quotation_reference_raw,
        quotation_date_raw = EXCLUDED.quotation_date_raw,
        quotation_date_normalized = EXCLUDED.quotation_date_normalized,
        currency_raw = EXCLUDED.currency_raw,
        currency_normalized = EXCLUDED.currency_normalized,
        project_description = EXCLUDED.project_description,
        customer_summary_redacted = EXCLUDED.customer_summary_redacted,
        quoted_total_raw = EXCLUDED.quoted_total_raw,
        quoted_total_normalized = EXCLUDED.quoted_total_normalized,
        tax_info_raw = EXCLUDED.tax_info_raw,
        tax_rate_normalized = EXCLUDED.tax_rate_normalized,
        discounts_raw = EXCLUDED.discounts_raw,
        requested_advance_raw = EXCLUDED.requested_advance_raw,
        requested_advance_normalized = EXCLUDED.requested_advance_normalized,
        payment_terms = EXCLUDED.payment_terms,
        commercial_terms = EXCLUDED.commercial_terms,
        source_locators = EXCLUDED.source_locators,
        extraction_warnings = EXCLUDED.extraction_warnings,
        raw_extracted_payload = EXCLUDED.raw_extracted_payload,
        financial_inconsistency_flagged = EXCLUDED.financial_inconsistency_flagged,
        financial_inconsistency_details = EXCLUDED.financial_inconsistency_details,
        extracted_at = v_now,
        updated_at = v_now;

    -- Always clear outdated chunks/embeddings when replacing extracted items
    DELETE FROM public.historical_document_chunks c
    WHERE c.company_id = v_job.company_id AND c.document_id = v_job.document_id;

    DELETE FROM public.historical_quotation_items i
    WHERE i.company_id = v_job.company_id AND i.document_id = v_job.document_id;

    FOR v_item IN SELECT * FROM pg_catalog.jsonb_array_elements(COALESCE(p_items, '[]'::jsonb)) LOOP
        INSERT INTO public.historical_quotation_items (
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
            missing_value_flags
        )
        VALUES (
            v_job.company_id,
            v_job.document_id,
            v_idx,
            COALESCE(NULLIF(v_item->>'item_category', ''), 'material'),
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
            (NULLIF(v_item->>'quantity_normalized', ''))::numeric(14, 4),
            NULLIF(v_item->>'unit_raw', ''),
            NULLIF(v_item->>'unit_normalized', ''),
            NULLIF(v_item->>'unit_rate_raw', ''),
            (NULLIF(v_item->>'unit_rate_normalized', ''))::numeric(14, 2),
            NULLIF(v_item->>'line_amount_raw', ''),
            (NULLIF(v_item->>'line_amount_normalized', ''))::numeric(14, 2),
            COALESCE(NULLIF(v_item->>'currency_code', ''), 'INR'),
            NULLIF(v_item->>'tax_rate_raw', ''),
            (NULLIF(v_item->>'page_number', ''))::integer,
            (NULLIF(v_item->>'table_index', ''))::integer,
            (NULLIF(v_item->>'row_index', ''))::integer,
            NULLIF(v_item->>'source_locator', ''),
            (NULLIF(v_item->>'confidence', ''))::numeric(4, 3),
            COALESCE(NULLIF(v_item->>'provenance', ''), 'deterministic'),
            v_item->'original_ai_snapshot',
            COALESCE((v_item->>'needs_review')::boolean, false),
            COALESCE(v_item->'missing_value_flags', '[]'::jsonb)
        )
        RETURNING * INTO v_row;
        v_inserted_items := v_inserted_items || pg_catalog.jsonb_build_array(pg_catalog.to_jsonb(v_row));
        v_idx := v_idx + 1;
    END LOOP;

    UPDATE public.historical_documents d
    SET
        extraction_status = 'completed',
        indexing_status = CASE WHEN v_job.stage = 'extraction_only' THEN 'pending' ELSE d.indexing_status END,
        document_date = COALESCE((NULLIF(p_extraction->>'quotation_date_normalized', ''))::date, d.document_date),
        source_reference = COALESCE(NULLIF(p_extraction->>'quotation_reference_raw', ''), d.source_reference),
        customer_redacted_summary = NULLIF(p_extraction->>'customer_summary_redacted', ''),
        page_count = p_page_count,
        ocr_used = COALESCE(p_ocr_used, false),
        ocr_status = COALESCE(NULLIF(p_ocr_status, ''), 'not_needed'),
        extraction_confidence = p_extraction_confidence,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;

    UPDATE public.historical_processing_jobs j
    SET
        progress_pct = CASE WHEN j.stage = 'extraction_only' THEN 100 ELSE 65 END,
        status = CASE WHEN j.stage = 'extraction_only' THEN 'completed' ELSE j.status END,
        completed_at = CASE WHEN j.stage = 'extraction_only' THEN v_now ELSE NULL END,
        lease_expires_at = CASE WHEN j.stage = 'extraction_only' THEN NULL ELSE j.lease_expires_at END,
        progress_message = CASE
            WHEN j.stage = 'extraction_only' THEN 'Extraction completed'
            ELSE 'Extraction persisted; indexing chunks'
        END,
        updated_at = v_now
    WHERE j.id = v_job.id;

    IF v_job.stage = 'extraction_only' THEN
        UPDATE public.historical_documents d
        SET processing_status = 'completed', updated_at = v_now
        WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'document_id', v_job.document_id,
        'items', v_inserted_items
    );
END;
$$;

REVOKE ALL ON FUNCTION public.persist_historical_extraction_result(uuid, text, integer, boolean, text, numeric, jsonb, jsonb, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.persist_historical_extraction_result(uuid, text, integer, boolean, text, numeric, jsonb, jsonb, bigint, text, text) TO authenticated;

-- =============================================================================
-- 3. Guard retry indexing_only prerequisite & expose saved extraction to worker
-- =============================================================================
CREATE OR REPLACE FUNCTION public.retry_historical_document_job(
    p_company_id uuid,
    p_document_id uuid,
    p_stage text DEFAULT 'full_pipeline',
    p_external_ai_authorized boolean DEFAULT NULL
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
    v_job public.historical_processing_jobs;
    v_next_ai boolean;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may retry or reprocess historical documents.'
            USING ERRCODE = '42501';
    END IF;

    IF p_stage NOT IN ('full_pipeline', 'extraction_only', 'indexing_only') THEN
        RAISE EXCEPTION 'Invalid processing stage.' USING ERRCODE = '22023';
    END IF;

    SELECT *
    INTO v_doc
    FROM public.historical_documents d
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Historical document not found.' USING ERRCODE = 'P0002';
    END IF;

    IF NOT v_doc.is_active THEN
        RAISE EXCEPTION 'Archived historical documents must be restored before reprocessing.'
            USING ERRCODE = '42501';
    END IF;

    IF p_stage = 'indexing_only' AND v_doc.extraction_status <> 'completed' THEN
        RAISE EXCEPTION 'Document extraction must complete before queuing indexing_only.'
            USING ERRCODE = '42501';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.historical_processing_jobs j
        WHERE j.company_id = p_company_id
          AND j.document_id = p_document_id
          AND j.status IN ('queued', 'processing')
    ) THEN
        RAISE EXCEPTION 'An active or queued processing job already exists for this document.'
            USING ERRCODE = '23505';
    END IF;

    v_next_ai := COALESCE(p_external_ai_authorized, v_doc.external_ai_authorized);

    UPDATE public.historical_documents d
    SET
        external_ai_authorized = v_next_ai,
        processing_status = 'queued',
        extraction_status = CASE WHEN p_stage = 'indexing_only' THEN d.extraction_status ELSE 'pending' END,
        indexing_status = 'pending',
        last_error_code = NULL,
        last_error_message = NULL,
        updated_by = v_user_id,
        updated_at = v_now,
        version = d.version + 1
    WHERE d.company_id = p_company_id AND d.id = p_document_id
    RETURNING * INTO v_doc;

    INSERT INTO public.historical_processing_jobs (
        company_id,
        document_id,
        stage,
        status,
        requested_by,
        external_ai_authorized,
        progress_pct,
        progress_message
    )
    VALUES (
        p_company_id,
        p_document_id,
        p_stage,
        'queued',
        v_user_id,
        v_next_ai,
        0,
        CASE WHEN p_stage = 'indexing_only' THEN 'Queued for search re-indexing' ELSE 'Queued for reprocessing' END
    )
    RETURNING * INTO v_job;

    RETURN pg_catalog.jsonb_build_object(
        'document', pg_catalog.to_jsonb(v_doc),
        'job', pg_catalog.to_jsonb(v_job)
    );
END;
$$;

REVOKE ALL ON FUNCTION public.retry_historical_document_job(uuid, uuid, text, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.retry_historical_document_job(uuid, uuid, text, boolean) TO authenticated;

CREATE OR REPLACE FUNCTION public.claim_historical_processing_job(
    p_worker_id text,
    p_lease_seconds integer DEFAULT 180,
    p_per_tenant_limit integer DEFAULT 2,
    p_expires_at_epoch bigint DEFAULT 0,
    p_key_id text DEFAULT '',
    p_attestation_hmac text DEFAULT ''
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
    v_msg text;
    v_job public.historical_processing_jobs;
    v_doc public.historical_documents;
    v_extraction jsonb := NULL;
    v_items jsonb := '[]'::jsonb;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Worker authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_lease_seconds < 30 OR p_lease_seconds > 900 OR p_per_tenant_limit < 1 OR p_per_tenant_limit > 20 THEN
        RAISE EXCEPTION 'Invalid worker lease or concurrency parameters.' USING ERRCODE = '22023';
    END IF;

    IF pg_catalog.btrim(COALESCE(p_worker_id, '')) = '' OR pg_catalog.strpos(p_worker_id, E'\n') > 0 THEN
        RAISE EXCEPTION 'Invalid worker identifier.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Worker attestation expired.' USING ERRCODE = '42501';
    END IF;

    v_msg := pg_catalog.concat_ws(
        E'\n',
        'wirequote:worker-claim:v1',
        pg_catalog.btrim(p_key_id),
        pg_catalog.lower(v_user_id::text),
        pg_catalog.btrim(p_worker_id),
        p_lease_seconds::text,
        p_per_tenant_limit::text,
        p_expires_at_epoch::text
    );

    IF NOT private._verify_worker_attestation_hmac(p_key_id, v_msg, p_attestation_hmac, 'wirequote:worker-claim:v1') THEN
        RAISE EXCEPTION 'Invalid worker claim attestation signature.' USING ERRCODE = '42501';
    END IF;

    WITH reaped AS (
        UPDATE public.historical_processing_jobs j
        SET
            status = CASE WHEN j.attempt_count < j.max_attempts THEN 'queued' ELSE 'failed' END,
            next_retry_at = CASE
                WHEN j.attempt_count < j.max_attempts
                    THEN v_now + pg_catalog.make_interval(secs => LEAST(120, 15 * GREATEST(1, j.attempt_count)))
                ELSE j.next_retry_at
            END,
            claimed_by_user_id = NULL,
            worker_id = NULL,
            lease_expires_at = NULL,
            last_error_code = 'worker_lease_expired',
            last_error_message = 'Worker lease expired before completion; recovered by queue reaper.',
            completed_at = CASE WHEN j.attempt_count < j.max_attempts THEN NULL ELSE v_now END,
            updated_at = v_now
        WHERE j.status = 'processing'
          AND j.lease_expires_at < v_now
        RETURNING j.company_id, j.document_id, j.status, j.last_error_code, j.last_error_message
    )
    UPDATE public.historical_documents d
    SET
        processing_status = r.status,
        last_error_code = r.last_error_code,
        last_error_message = r.last_error_message,
        updated_at = v_now
    FROM reaped r
    WHERE d.company_id = r.company_id AND d.id = r.document_id;

    SELECT j.*
    INTO v_job
    FROM public.historical_processing_jobs j
    JOIN public.historical_documents d
      ON d.company_id = j.company_id AND d.id = j.document_id
    WHERE j.status = 'queued'
      AND d.is_active = true
      AND j.next_retry_at <= v_now
      AND (
          SELECT COUNT(*)
          FROM public.historical_processing_jobs active_j
          WHERE active_j.company_id = j.company_id
            AND active_j.status = 'processing'
      ) < p_per_tenant_limit
    ORDER BY j.priority ASC, j.next_retry_at ASC, j.created_at ASC
    FOR UPDATE OF j SKIP LOCKED
    LIMIT 1;

    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    UPDATE public.historical_processing_jobs j
    SET
        status = 'processing',
        attempt_count = j.attempt_count + 1,
        worker_id = pg_catalog.btrim(p_worker_id),
        claimed_by_user_id = v_user_id,
        claimed_at = v_now,
        started_at = COALESCE(j.started_at, v_now),
        heartbeat_at = v_now,
        lease_expires_at = v_now + pg_catalog.make_interval(secs => p_lease_seconds),
        progress_pct = GREATEST(j.progress_pct, 5),
        progress_message = 'Claimed by background worker',
        updated_at = v_now
    WHERE j.id = v_job.id
    RETURNING * INTO v_job;

    UPDATE public.historical_documents d
    SET
        processing_status = 'processing',
        extraction_status = CASE WHEN v_job.stage = 'indexing_only' THEN d.extraction_status ELSE 'processing' END,
        indexing_status = CASE WHEN v_job.stage = 'extraction_only' THEN d.indexing_status ELSE 'processing' END,
        attempt_count = d.attempt_count + 1,
        updated_at = v_now
    WHERE d.company_id = v_job.company_id AND d.id = v_job.document_id
    RETURNING * INTO v_doc;

    IF v_job.stage = 'indexing_only' THEN
        SELECT pg_catalog.to_jsonb(e)
        INTO v_extraction
        FROM public.historical_quotation_extractions e
        WHERE e.company_id = v_job.company_id AND e.document_id = v_job.document_id;

        SELECT COALESCE(
            pg_catalog.jsonb_agg(pg_catalog.to_jsonb(i) ORDER BY i.line_index ASC),
            '[]'::jsonb
        )
        INTO v_items
        FROM public.historical_quotation_items i
        WHERE i.company_id = v_job.company_id AND i.document_id = v_job.document_id;
    END IF;

    RETURN pg_catalog.jsonb_build_object(
        'job', pg_catalog.to_jsonb(v_job),
        'document', pg_catalog.to_jsonb(v_doc),
        'extraction', v_extraction,
        'items', v_items
    );
END;
$$;

REVOKE ALL ON FUNCTION public.claim_historical_processing_job(text, integer, integer, bigint, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.claim_historical_processing_job(text, integer, integer, bigint, text, text) TO authenticated;

COMMIT;
