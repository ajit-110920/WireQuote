-- WireQuote Phase 3, Milestone 3.6 — Migration 0013:
-- Server-Attested Immutable Finalized Quotation Document Snapshots,
-- Bounded Finalization Attempts, Private Secret Verification, Write-Once Storage,
-- and Fail-Safe Atomic Issuance RPC.
-- Apply order: after 0012_quotation_lifecycle_advance_payments.sql.
-- Does NOT modify previously applied migrations 0001-0011.
-- Manual Post-Migration Requirement:
--   Configure an active 32+ char signing secret in private.document_signing_secrets
--   matching QUOTATION_ATTESTATION_SECRET / QUOTATION_ATTESTATION_KEY_ID in backend/.env.
--   Never embed real secrets inside migration files.

BEGIN;

-- =============================================================================
-- 1. Extend quotation_document_templates with Advance & Balance Presentation Flag
-- =============================================================================
ALTER TABLE public.quotation_document_templates
    ADD COLUMN IF NOT EXISTS show_advance_balance boolean NOT NULL DEFAULT true;

GRANT INSERT (show_advance_balance), UPDATE (show_advance_balance)
    ON TABLE public.quotation_document_templates
    TO authenticated;

-- =============================================================================
-- 2. Private Signing Secret Store & Pure PostgreSQL HMAC-SHA256 / Canonical JSON
--    (Zero API access for anon, authenticated, and service_role; rotation-ready)
-- =============================================================================
CREATE SCHEMA IF NOT EXISTS private;
REVOKE ALL ON SCHEMA private FROM PUBLIC, anon, authenticated, service_role;

CREATE TABLE IF NOT EXISTS private.document_signing_secrets (
    secret_version text PRIMARY KEY CHECK (char_length(btrim(secret_version)) BETWEEN 1 AND 32),
    secret_value text NOT NULL CHECK (char_length(secret_value) >= 32),
    is_active boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    rotated_at timestamptz
);

ALTER TABLE private.document_signing_secrets ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE private.document_signing_secrets FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION private._hmac_sha256_hex(
    p_secret text,
    p_message text
)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_key_bytes bytea := pg_catalog.convert_to(COALESCE(p_secret, ''), 'UTF8');
    v_block bytea;
    v_ipad bytea := pg_catalog.decode(pg_catalog.repeat('00', 64), 'hex');
    v_opad bytea := pg_catalog.decode(pg_catalog.repeat('00', 64), 'hex');
    v_i integer;
    v_b integer;
    v_inner bytea;
    v_outer bytea;
BEGIN
    IF pg_catalog.octet_length(v_key_bytes) > 64 THEN
        v_key_bytes := pg_catalog.sha256(v_key_bytes);
    END IF;

    v_block := v_key_bytes || pg_catalog.decode(pg_catalog.repeat('00', 64 - pg_catalog.octet_length(v_key_bytes)), 'hex');

    FOR v_i IN 0..63 LOOP
        v_b := pg_catalog.get_byte(v_block, v_i);
        v_ipad := pg_catalog.set_byte(v_ipad, v_i, v_b # 54);
        v_opad := pg_catalog.set_byte(v_opad, v_i, v_b # 92);
    END LOOP;

    v_inner := pg_catalog.sha256(v_ipad || pg_catalog.convert_to(COALESCE(p_message, ''), 'UTF8'));
    v_outer := pg_catalog.sha256(v_opad || v_inner);
    RETURN pg_catalog.encode(v_outer, 'hex');
END;
$$;

REVOKE ALL ON FUNCTION private._hmac_sha256_hex(text, text) FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION private._constant_time_hex_equals(
    p_a text,
    p_b text
)
RETURNS boolean
LANGUAGE plpgsql
IMMUTABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_a text := pg_catalog.lower(pg_catalog.btrim(COALESCE(p_a, '')));
    v_b text := pg_catalog.lower(pg_catalog.btrim(COALESCE(p_b, '')));
    v_ba bytea;
    v_bb bytea;
    v_i integer;
    v_diff integer := 0;
BEGIN
    IF pg_catalog.char_length(v_a) <> 64
       OR pg_catalog.char_length(v_b) <> 64
       OR v_a !~ '^[0-9a-f]{64}$'
       OR v_b !~ '^[0-9a-f]{64}$' THEN
        RETURN false;
    END IF;

    v_ba := pg_catalog.convert_to(v_a, 'UTF8');
    v_bb := pg_catalog.convert_to(v_b, 'UTF8');
    FOR v_i IN 0..63 LOOP
        v_diff := v_diff | (pg_catalog.get_byte(v_ba, v_i) # pg_catalog.get_byte(v_bb, v_i));
    END LOOP;
    RETURN (v_diff = 0);
END;
$$;

REVOKE ALL ON FUNCTION private._constant_time_hex_equals(text, text) FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION private._verify_attestation_hmac(
    p_key_id text,
    p_message text,
    p_provided_hmac text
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
    SELECT dss.secret_value
    INTO v_secret
    FROM private.document_signing_secrets dss
    WHERE dss.secret_version = pg_catalog.btrim(COALESCE(p_key_id, ''))
      AND dss.is_active = true;

    IF NOT FOUND OR pg_catalog.char_length(COALESCE(v_secret, '')) < 32 THEN
        RAISE EXCEPTION 'Document attestation signing key is not configured or inactive.'
            USING ERRCODE = '42501';
    END IF;

    v_expected := private._hmac_sha256_hex(v_secret, p_message);
    RETURN private._constant_time_hex_equals(v_expected, p_provided_hmac);
END;
$$;

REVOKE ALL ON FUNCTION private._verify_attestation_hmac(text, text, text) FROM PUBLIC, anon, authenticated, service_role;

CREATE OR REPLACE FUNCTION public._canonical_json_text(p_val jsonb)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_type text;
    v_result text;
BEGIN
    IF p_val IS NULL THEN
        RETURN 'null';
    END IF;
    v_type := pg_catalog.jsonb_typeof(p_val);
    IF v_type = 'object' THEN
        SELECT '{' || COALESCE(
            pg_catalog.string_agg(
                pg_catalog.to_json(e.key)::text || ':' || public._canonical_json_text(e.value),
                ',' ORDER BY e.key COLLATE "C"
            ),
            ''
        ) || '}'
        INTO v_result
        FROM pg_catalog.jsonb_each(p_val) AS e(key, value);
        RETURN v_result;
    ELSIF v_type = 'array' THEN
        SELECT '[' || COALESCE(
            pg_catalog.string_agg(
                public._canonical_json_text(a.elem),
                ',' ORDER BY a.ord
            ),
            ''
        ) || ']'
        INTO v_result
        FROM pg_catalog.jsonb_array_elements(p_val) WITH ORDINALITY AS a(elem, ord);
        RETURN v_result;
    ELSE
        RETURN p_val::text;
    END IF;
END;
$$;

REVOKE ALL ON FUNCTION public._canonical_json_text(jsonb) FROM PUBLIC, anon, authenticated;

-- =============================================================================
-- 3. Bounded Finalization Attempts & Orphan Artifact Tracking
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_finalization_attempts (
    id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    expected_version integer NOT NULL CHECK (expected_version >= 1),
    key_id text NOT NULL CHECK (char_length(btrim(key_id)) BETWEEN 1 AND 32),
    expected_pdf_path text NOT NULL,
    expected_docx_path text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'finalized', 'failed', 'abandoned', 'expired')
    ),
    initiated_by uuid NOT NULL REFERENCES auth.users(id),
    expires_at timestamptz NOT NULL,
    expires_at_epoch bigint NOT NULL CHECK (expires_at_epoch > 0),
    storage_cleaned_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT fk_qfa_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id) ON DELETE CASCADE,
    CONSTRAINT chk_qfa_pdf_path_format CHECK (
        expected_pdf_path NOT LIKE '%..%'
        AND expected_pdf_path = (
            company_id::text || '/quotations/' || quotation_id::text || '/final/' || id::text || '/quotation.pdf'
        )
    ),
    CONSTRAINT chk_qfa_docx_path_format CHECK (
        expected_docx_path NOT LIKE '%..%'
        AND expected_docx_path = (
            company_id::text || '/quotations/' || quotation_id::text || '/final/' || id::text || '/quotation.docx'
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_qfa_quote_status_expires
    ON public.quotation_finalization_attempts (company_id, quotation_id, status, expires_at DESC);

CREATE INDEX IF NOT EXISTS idx_qfa_quote_created
    ON public.quotation_finalization_attempts (company_id, quotation_id, created_at DESC);

DROP TRIGGER IF EXISTS trg_qfa_updated_at ON public.quotation_finalization_attempts;
CREATE TRIGGER trg_qfa_updated_at
    BEFORE UPDATE ON public.quotation_finalization_attempts
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

ALTER TABLE public.quotation_finalization_attempts ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_finalization_attempts FROM PUBLIC, anon, authenticated;
GRANT ALL ON TABLE public.quotation_finalization_attempts TO service_role;

-- =============================================================================
-- 4. Immutable Finalized Document Snapshots Table (Write-Once, No Update/Delete)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_document_snapshots (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    attempt_id uuid NOT NULL,
    quotation_version integer NOT NULL CHECK (quotation_version >= 1),
    revision_number integer NOT NULL CHECK (revision_number >= 1),
    quotation_number text NOT NULL CHECK (char_length(btrim(quotation_number)) BETWEEN 1 AND 64),
    snapshot_payload jsonb NOT NULL,
    template_snapshot jsonb NOT NULL,
    company_snapshot jsonb NOT NULL,
    customer_snapshot jsonb NOT NULL,
    advance_balance_snapshot jsonb NOT NULL,
    snapshot_digest text NOT NULL CHECK (snapshot_digest ~ '^[0-9a-f]{64}$'),
    template_branding_digest text NOT NULL CHECK (template_branding_digest ~ '^[0-9a-f]{64}$'),
    document_generator_version text NOT NULL CHECK (char_length(btrim(document_generator_version)) BETWEEN 1 AND 64),
    pdf_storage_path text NOT NULL,
    pdf_sha256 text NOT NULL CHECK (pdf_sha256 ~ '^[0-9a-f]{64}$'),
    pdf_size_bytes integer NOT NULL CHECK (pdf_size_bytes > 0 AND pdf_size_bytes <= 26214400),
    docx_storage_path text NOT NULL,
    docx_sha256 text NOT NULL CHECK (docx_sha256 ~ '^[0-9a-f]{64}$'),
    docx_size_bytes integer NOT NULL CHECK (docx_size_bytes > 0 AND docx_size_bytes <= 26214400),
    finalized_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    finalized_by uuid NOT NULL REFERENCES auth.users(id),
    CONSTRAINT uq_quotation_document_snapshots_company_quote UNIQUE (company_id, quotation_id),
    CONSTRAINT uq_quotation_document_snapshots_attempt UNIQUE (attempt_id),
    CONSTRAINT fk_quotation_document_snapshots_company_quote
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id),
    CONSTRAINT fk_quotation_document_snapshots_attempt
        FOREIGN KEY (attempt_id)
        REFERENCES public.quotation_finalization_attempts(id),
    CONSTRAINT chk_snapshot_pdf_path_format CHECK (
        pdf_storage_path NOT LIKE '%..%'
        AND pdf_storage_path = (
            company_id::text || '/quotations/' || quotation_id::text || '/final/' || attempt_id::text || '/quotation.pdf'
        )
    ),
    CONSTRAINT chk_snapshot_docx_path_format CHECK (
        docx_storage_path NOT LIKE '%..%'
        AND docx_storage_path = (
            company_id::text || '/quotations/' || quotation_id::text || '/final/' || attempt_id::text || '/quotation.docx'
        )
    )
);

CREATE INDEX IF NOT EXISTS idx_quotation_document_snapshots_company_quote
    ON public.quotation_document_snapshots (company_id, quotation_id);

ALTER TABLE public.quotation_document_snapshots ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_document_snapshots FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_document_snapshots TO authenticated;
GRANT ALL ON TABLE public.quotation_document_snapshots TO service_role;

DROP POLICY IF EXISTS quotation_document_snapshots_select_member ON public.quotation_document_snapshots;
CREATE POLICY quotation_document_snapshots_select_member
    ON public.quotation_document_snapshots
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP TRIGGER IF EXISTS trg_quotation_document_snapshots_immutable ON public.quotation_document_snapshots;
CREATE TRIGGER trg_quotation_document_snapshots_immutable
    BEFORE UPDATE OR DELETE ON public.quotation_document_snapshots
    FOR EACH ROW
    EXECUTE FUNCTION public.block_append_only_mutations();

-- =============================================================================
-- 5. Dedicated Private Bucket `quotation-documents` + Attempt-Bound Write-Once RLS
--    Preserves existing 2 MB image-only `company-assets` bucket untouched.
-- =============================================================================
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'quotation-documents',
    'quotation-documents',
    false,
    26214400,
    ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    ]::text[]
)
ON CONFLICT (id) DO UPDATE
SET public = EXCLUDED.public,
    file_size_limit = EXCLUDED.file_size_limit,
    allowed_mime_types = EXCLUDED.allowed_mime_types;

CREATE OR REPLACE FUNCTION public._can_insert_finalized_document(p_object_name text)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := (SELECT auth.uid());
    v_parts text[];
    v_company_id uuid;
    v_quotation_id uuid;
    v_attempt_id uuid;
    v_filename text;
    v_now timestamptz := timezone('utc', now());
BEGIN
    IF v_user_id IS NULL OR p_object_name IS NULL OR p_object_name LIKE '%..%' THEN
        RETURN false;
    END IF;

    v_parts := pg_catalog.string_to_array(p_object_name, '/');
    IF pg_catalog.array_length(v_parts, 1) <> 6 THEN
        RETURN false;
    END IF;
    IF v_parts[2] <> 'quotations' OR v_parts[4] <> 'final' THEN
        RETURN false;
    END IF;
    v_filename := v_parts[6];
    IF v_filename NOT IN ('quotation.pdf', 'quotation.docx') THEN
        RETURN false;
    END IF;

    BEGIN
        v_company_id := v_parts[1]::uuid;
        v_quotation_id := v_parts[3]::uuid;
        v_attempt_id := v_parts[5]::uuid;
    EXCEPTION WHEN invalid_text_representation THEN
        RETURN false;
    END;

    IF NOT public.can_edit_company_quotations(v_company_id) THEN
        RETURN false;
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM public.quotation_finalization_attempts a
        JOIN public.quotations q
          ON q.id = a.quotation_id AND q.company_id = a.company_id
        WHERE a.id = v_attempt_id
          AND a.company_id = v_company_id
          AND a.quotation_id = v_quotation_id
          AND a.initiated_by = v_user_id
          AND a.status = 'pending'
          AND a.expires_at > v_now
          AND a.expected_version = q.version
          AND p_object_name IN (a.expected_pdf_path, a.expected_docx_path)
          AND q.status = 'draft'
          AND q.is_active = true
          AND q.is_finalized = false
          AND NOT EXISTS (
              SELECT 1
              FROM public.quotation_document_snapshots s
              WHERE s.company_id = v_company_id
                AND s.quotation_id = v_quotation_id
          )
    );
END;
$$;

REVOKE ALL ON FUNCTION public._can_insert_finalized_document(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public._can_insert_finalized_document(text) TO authenticated;

CREATE OR REPLACE FUNCTION public._can_delete_abandoned_document(p_object_name text)
RETURNS boolean
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := (SELECT auth.uid());
    v_parts text[];
    v_company_id uuid;
    v_quotation_id uuid;
    v_attempt_id uuid;
    v_now timestamptz := timezone('utc', now());
BEGIN
    IF v_user_id IS NULL OR p_object_name IS NULL OR p_object_name LIKE '%..%' THEN
        RETURN false;
    END IF;

    v_parts := pg_catalog.string_to_array(p_object_name, '/');
    IF pg_catalog.array_length(v_parts, 1) <> 6 THEN
        RETURN false;
    END IF;
    IF v_parts[2] <> 'quotations' OR v_parts[4] <> 'final' OR v_parts[6] NOT IN ('quotation.pdf', 'quotation.docx') THEN
        RETURN false;
    END IF;

    BEGIN
        v_company_id := v_parts[1]::uuid;
        v_quotation_id := v_parts[3]::uuid;
        v_attempt_id := v_parts[5]::uuid;
    EXCEPTION WHEN invalid_text_representation THEN
        RETURN false;
    END;

    IF NOT public.can_edit_company_quotations(v_company_id) THEN
        RETURN false;
    END IF;

    RETURN EXISTS (
        SELECT 1
        FROM public.quotation_finalization_attempts a
        JOIN public.quotations q
          ON q.id = a.quotation_id AND q.company_id = a.company_id
        WHERE a.id = v_attempt_id
          AND a.company_id = v_company_id
          AND a.quotation_id = v_quotation_id
          AND p_object_name IN (a.expected_pdf_path, a.expected_docx_path)
          AND q.status = 'draft'
          AND q.is_finalized = false
          AND (
              a.status IN ('failed', 'abandoned', 'expired')
              OR (a.status = 'pending' AND a.expires_at <= v_now)
          )
          AND NOT EXISTS (
              SELECT 1
              FROM public.quotation_document_snapshots s
              WHERE s.company_id = a.company_id
                AND (s.pdf_storage_path = p_object_name OR s.docx_storage_path = p_object_name)
          )
    );
END;
$$;

REVOKE ALL ON FUNCTION public._can_delete_abandoned_document(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public._can_delete_abandoned_document(text) TO authenticated;

DROP POLICY IF EXISTS quotation_documents_select_member ON storage.objects;
CREATE POLICY quotation_documents_select_member
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'quotation-documents'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] = 'quotations'
        AND (storage.foldername(name))[3] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[4] = 'final'
        AND public.is_company_member(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS quotation_documents_insert_final ON storage.objects;
CREATE POLICY quotation_documents_insert_final
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'quotation-documents'
        AND public._can_insert_finalized_document(name)
        AND (
            (regexp_replace(name, '^.*/', '') = 'quotation.pdf' AND COALESCE(metadata->>'mimetype', 'application/pdf') = 'application/pdf')
            OR (
                regexp_replace(name, '^.*/', '') = 'quotation.docx'
                AND COALESCE(metadata->>'mimetype', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
                    = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            )
        )
    );

DROP POLICY IF EXISTS quotation_documents_delete_abandoned_attempt ON storage.objects;
CREATE POLICY quotation_documents_delete_abandoned_attempt
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'quotation-documents'
        AND public._can_delete_abandoned_document(name)
    );

-- =============================================================================
-- 6. Bounded Finalization Attempt Lifecycle & Cleanup RPCs
-- =============================================================================
CREATE OR REPLACE FUNCTION public.begin_quotation_finalization_attempt(
    p_company_id uuid,
    p_quotation_id uuid,
    p_expected_version integer,
    p_attempt_id uuid,
    p_pdf_storage_path text,
    p_docx_storage_path text,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_attempt_hmac text
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.quotations;
    v_now timestamptz := timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(extract(epoch from v_now))::bigint;
    v_exp_ts timestamptz;
    v_canon text;
    v_active_pending integer;
    v_recent_attempts integer;
    v_expected_pdf text;
    v_expected_docx text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Only authorized quotation editors may initiate finalization.'
            USING ERRCODE = '42501';
    END IF;

    IF p_attempt_id IS NULL OR p_expected_version IS NULL OR p_expected_version < 1 THEN
        RAISE EXCEPTION 'Valid attempt_id and expected_version are required.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch IS NULL OR p_expires_at_epoch <= v_now_epoch OR p_expires_at_epoch > (v_now_epoch + 900) THEN
        RAISE EXCEPTION 'Finalization attempt expiration is invalid or expired.' USING ERRCODE = '22023';
    END IF;

    v_expected_pdf := p_company_id::text || '/quotations/' || p_quotation_id::text || '/final/' || p_attempt_id::text || '/quotation.pdf';
    v_expected_docx := p_company_id::text || '/quotations/' || p_quotation_id::text || '/final/' || p_attempt_id::text || '/quotation.docx';
    IF p_pdf_storage_path IS DISTINCT FROM v_expected_pdf OR p_docx_storage_path IS DISTINCT FROM v_expected_docx THEN
        RAISE EXCEPTION 'Finalization attempt storage paths do not match canonical attempt scope.' USING ERRCODE = '22023';
    END IF;

    v_canon := pg_catalog.array_to_string(
        ARRAY[
            'wirequote:attempt:v1',
            pg_catalog.btrim(COALESCE(p_key_id, '')),
            pg_catalog.lower(p_company_id::text),
            pg_catalog.lower(p_quotation_id::text),
            p_expected_version::text,
            pg_catalog.lower(p_attempt_id::text),
            p_pdf_storage_path,
            p_docx_storage_path,
            p_expires_at_epoch::text
        ],
        E'\n'
    );

    IF NOT private._verify_attestation_hmac(p_key_id, v_canon, p_attempt_hmac) THEN
        RAISE EXCEPTION 'Invalid or forged finalization attempt server attestation.' USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_existing
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.is_active = false THEN
        RAISE EXCEPTION 'Archived quotations cannot be finalized or sent.' USING ERRCODE = '42501';
    END IF;

    IF v_existing.is_finalized = true OR v_existing.status <> 'draft' THEN
        RAISE EXCEPTION 'Only unfinalized draft quotations can be finalized.' USING ERRCODE = '42501';
    END IF;

    IF v_existing.version <> p_expected_version THEN
        RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
            p_expected_version, v_existing.version
            USING ERRCODE = '40001';
    END IF;

    -- Auto-expire past-due pending attempts for this quotation cleanly
    UPDATE public.quotation_finalization_attempts
    SET status = 'expired'
    WHERE company_id = p_company_id
      AND quotation_id = p_quotation_id
      AND status = 'pending'
      AND expires_at <= v_now;

    SELECT
        COUNT(*) FILTER (WHERE status = 'pending' AND expires_at > v_now),
        COUNT(*) FILTER (WHERE created_at >= (v_now - interval '15 minutes') AND status <> 'finalized')
    INTO v_active_pending, v_recent_attempts
    FROM public.quotation_finalization_attempts a
    WHERE a.company_id = p_company_id
      AND a.quotation_id = p_quotation_id;

    IF v_active_pending >= 2 THEN
        RAISE EXCEPTION 'Too many concurrent finalization attempts are already in progress for this quotation.'
            USING ERRCODE = '42901';
    END IF;

    IF v_recent_attempts >= 10 THEN
        RAISE EXCEPTION 'Excessive draft finalization attempts detected; please wait before retrying.'
            USING ERRCODE = '42901';
    END IF;

    v_exp_ts := pg_catalog.to_timestamp(p_expires_at_epoch);

    INSERT INTO public.quotation_finalization_attempts (
        id, company_id, quotation_id, expected_version, key_id,
        expected_pdf_path, expected_docx_path, status, initiated_by,
        expires_at, expires_at_epoch
    )
    VALUES (
        p_attempt_id, p_company_id, p_quotation_id, p_expected_version, pg_catalog.btrim(p_key_id),
        p_pdf_storage_path, p_docx_storage_path, 'pending', v_user_id,
        v_exp_ts, p_expires_at_epoch
    );

    RETURN jsonb_build_object(
        'attempt_id', p_attempt_id,
        'expires_at_epoch', p_expires_at_epoch,
        'status', 'pending'
    );
END;
$$;

REVOKE ALL ON FUNCTION public.begin_quotation_finalization_attempt(
    uuid, uuid, integer, uuid, text, text, bigint, text, text
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.begin_quotation_finalization_attempt(
    uuid, uuid, integer, uuid, text, text, bigint, text, text
) TO authenticated;

CREATE OR REPLACE FUNCTION public.abandon_quotation_finalization_attempt(
    p_company_id uuid,
    p_quotation_id uuid,
    p_attempt_id uuid,
    p_status text DEFAULT 'failed'
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_attempt public.quotation_finalization_attempts;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions.' USING ERRCODE = '42501';
    END IF;

    IF p_status NOT IN ('failed', 'abandoned') THEN
        RAISE EXCEPTION 'Invalid abandonment status.' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_attempt
    FROM public.quotation_finalization_attempts a
    WHERE a.id = p_attempt_id
      AND a.company_id = p_company_id
      AND a.quotation_id = p_quotation_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Finalization attempt not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_attempt.initiated_by <> v_user_id AND NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only the initiating editor or company admin may mark this attempt abandoned.'
            USING ERRCODE = '42501';
    END IF;

    IF v_attempt.status = 'finalized' THEN
        RAISE EXCEPTION 'Finalized attempts cannot be abandoned.' USING ERRCODE = '42501';
    END IF;

    IF v_attempt.status = 'pending' THEN
        UPDATE public.quotation_finalization_attempts
        SET status = p_status
        WHERE id = p_attempt_id;
    END IF;

    RETURN jsonb_build_object(
        'attempt_id', v_attempt.id,
        'status', CASE WHEN v_attempt.status = 'pending' THEN p_status ELSE v_attempt.status END,
        'pdf_storage_path', v_attempt.expected_pdf_path,
        'docx_storage_path', v_attempt.expected_docx_path
    );
END;
$$;

REVOKE ALL ON FUNCTION public.abandon_quotation_finalization_attempt(uuid, uuid, uuid, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.abandon_quotation_finalization_attempt(uuid, uuid, uuid, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.list_cleanable_finalization_attempts(
    p_company_id uuid,
    p_quotation_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_quote public.quotations;
    v_now timestamptz := timezone('utc', now());
    v_rows jsonb;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions.' USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_quote
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_quote.is_finalized = true OR v_quote.status <> 'draft' THEN
        RETURN '[]'::jsonb;
    END IF;

    UPDATE public.quotation_finalization_attempts
    SET status = 'expired'
    WHERE company_id = p_company_id
      AND quotation_id = p_quotation_id
      AND status = 'pending'
      AND expires_at <= v_now;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'attempt_id', a.id,
                'pdf_storage_path', a.expected_pdf_path,
                'docx_storage_path', a.expected_docx_path,
                'status', a.status
            )
            ORDER BY a.created_at ASC
        ),
        '[]'::jsonb
    )
    INTO v_rows
    FROM public.quotation_finalization_attempts a
    WHERE a.company_id = p_company_id
      AND a.quotation_id = p_quotation_id
      AND a.status IN ('failed', 'abandoned', 'expired')
      AND a.storage_cleaned_at IS NULL
      AND NOT EXISTS (
          SELECT 1
          FROM public.quotation_document_snapshots s
          WHERE s.company_id = a.company_id
            AND s.quotation_id = a.quotation_id
            AND (s.pdf_storage_path IN (a.expected_pdf_path, a.expected_docx_path)
                 OR s.docx_storage_path IN (a.expected_pdf_path, a.expected_docx_path))
      );

    RETURN v_rows;
END;
$$;

REVOKE ALL ON FUNCTION public.list_cleanable_finalization_attempts(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.list_cleanable_finalization_attempts(uuid, uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.mark_finalization_attempt_cleaned(
    p_company_id uuid,
    p_quotation_id uuid,
    p_attempt_id uuid
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_attempt public.quotation_finalization_attempts;
    v_now timestamptz := timezone('utc', now());
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions.' USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_attempt
    FROM public.quotation_finalization_attempts a
    WHERE a.id = p_attempt_id
      AND a.company_id = p_company_id
      AND a.quotation_id = p_quotation_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Finalization attempt not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_attempt.status NOT IN ('failed', 'abandoned', 'expired') THEN
        RAISE EXCEPTION 'Only failed, abandoned, or expired attempts can be marked cleaned.'
            USING ERRCODE = '42501';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM storage.objects o
        WHERE o.bucket_id = 'quotation-documents'
          AND o.name IN (v_attempt.expected_pdf_path, v_attempt.expected_docx_path)
    ) THEN
        RAISE EXCEPTION 'Attempt storage objects must be deleted via Storage API before marking cleaned.'
            USING ERRCODE = '22023';
    END IF;

    UPDATE public.quotation_finalization_attempts
    SET storage_cleaned_at = v_now
    WHERE id = p_attempt_id;

    RETURN jsonb_build_object('attempt_id', p_attempt_id, 'cleaned', true);
END;
$$;

REVOKE ALL ON FUNCTION public.mark_finalization_attempt_cleaned(uuid, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.mark_finalization_attempt_cleaned(uuid, uuid, uuid) TO authenticated;

-- =============================================================================
-- 7. Atomic Server-Attested Quotation Finalization & Issuance RPC
-- =============================================================================
CREATE OR REPLACE FUNCTION public.finalize_and_issue_quotation(
    p_company_id uuid,
    p_quotation_id uuid,
    p_expected_version integer,
    p_attempt_id uuid,
    p_expires_at_epoch bigint,
    p_key_id text,
    p_snapshot_digest text,
    p_template_branding_digest text,
    p_attestation_hmac text,
    p_snapshot_payload jsonb,
    p_template_snapshot jsonb,
    p_company_snapshot jsonb,
    p_customer_snapshot jsonb,
    p_advance_balance_snapshot jsonb,
    p_document_generator_version text,
    p_pdf_storage_path text,
    p_pdf_sha256 text,
    p_pdf_size_bytes integer,
    p_docx_storage_path text,
    p_docx_sha256 text,
    p_docx_size_bytes integer
)
RETURNS public.quotations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.quotations;
    v_parent public.quotations;
    v_attempt public.quotation_finalization_attempts;
    v_comp public.companies;
    v_tpl public.quotation_document_templates;
    v_updated public.quotations;
    v_item_count integer;
    v_snap_tpl_id uuid;
    v_now timestamptz := timezone('utc', now());
    v_now_epoch bigint := pg_catalog.floor(extract(epoch from v_now))::bigint;
    v_calc_snapshot_digest text;
    v_calc_tb_digest text;
    v_canon text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Only authorized quotation editors may finalize and issue quotations.'
            USING ERRCODE = '42501';
    END IF;

    IF p_snapshot_payload IS NULL OR pg_catalog.jsonb_typeof(p_snapshot_payload) <> 'object'
       OR p_template_snapshot IS NULL OR pg_catalog.jsonb_typeof(p_template_snapshot) <> 'object'
       OR p_company_snapshot IS NULL OR pg_catalog.jsonb_typeof(p_company_snapshot) <> 'object'
       OR p_customer_snapshot IS NULL OR pg_catalog.jsonb_typeof(p_customer_snapshot) <> 'object'
       OR p_advance_balance_snapshot IS NULL OR pg_catalog.jsonb_typeof(p_advance_balance_snapshot) <> 'object' THEN
        RAISE EXCEPTION 'All immutable document snapshot payloads are required.' USING ERRCODE = '22023';
    END IF;

    IF p_pdf_size_bytes IS NULL OR p_pdf_size_bytes < 1 OR p_pdf_size_bytes > 26214400
       OR p_docx_size_bytes IS NULL OR p_docx_size_bytes < 1 OR p_docx_size_bytes > 26214400 THEN
        RAISE EXCEPTION 'Finalized artifact byte sizes must be between 1 and 26214400.' USING ERRCODE = '22023';
    END IF;

    IF p_expires_at_epoch IS NULL OR p_expires_at_epoch < v_now_epoch THEN
        RAISE EXCEPTION 'Finalization server attestation has expired.' USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_comp FROM public.companies c WHERE c.id = p_company_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Company not found.' USING ERRCODE = 'P0002';
    END IF;

    SELECT * INTO v_existing
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.is_active = false THEN
        RAISE EXCEPTION 'Archived quotations cannot be finalized or sent.' USING ERRCODE = '42501';
    END IF;

    IF v_existing.is_finalized = true OR v_existing.status <> 'draft' THEN
        RAISE EXCEPTION 'Only unfinalized draft quotations can be finalized.' USING ERRCODE = '42501';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version < 1 OR v_existing.version <> p_expected_version THEN
        RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
            p_expected_version, v_existing.version
            USING ERRCODE = '40001';
    END IF;

    -- Lock bounded attempt and enforce single-use, ownership, version, path, and expiration checks
    SELECT * INTO v_attempt
    FROM public.quotation_finalization_attempts a
    WHERE a.id = p_attempt_id
      AND a.company_id = p_company_id
      AND a.quotation_id = p_quotation_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Valid finalization attempt record is required before issuance.' USING ERRCODE = '42501';
    END IF;

    IF v_attempt.status <> 'pending' THEN
        RAISE EXCEPTION 'Finalization attempt has already been consumed or closed (status: %).', v_attempt.status
            USING ERRCODE = '42501';
    END IF;

    IF v_attempt.initiated_by <> v_user_id THEN
        RAISE EXCEPTION 'Finalization attempt belongs to a different authenticated user.' USING ERRCODE = '42501';
    END IF;

    IF v_attempt.expires_at <= v_now OR v_attempt.expires_at_epoch <> p_expires_at_epoch THEN
        UPDATE public.quotation_finalization_attempts SET status = 'expired' WHERE id = v_attempt.id;
        RAISE EXCEPTION 'Finalization attempt has expired; please retry finalization.' USING ERRCODE = '42501';
    END IF;

    IF v_attempt.expected_version <> v_existing.version OR v_attempt.key_id <> pg_catalog.btrim(COALESCE(p_key_id, '')) THEN
        RAISE EXCEPTION 'Finalization attempt does not match current quotation version or key ID.' USING ERRCODE = '40001';
    END IF;

    IF p_pdf_storage_path IS DISTINCT FROM v_attempt.expected_pdf_path
       OR p_docx_storage_path IS DISTINCT FROM v_attempt.expected_docx_path THEN
        RAISE EXCEPTION 'Finalized artifact paths do not match bound attempt paths.' USING ERRCODE = '22023';
    END IF;

    -- Recompute deterministic canonical digests directly inside PostgreSQL
    v_calc_snapshot_digest := pg_catalog.encode(
        pg_catalog.sha256(pg_catalog.convert_to(public._canonical_json_text(p_snapshot_payload), 'UTF8')),
        'hex'
    );
    IF v_calc_snapshot_digest <> pg_catalog.lower(COALESCE(p_snapshot_digest, '')) THEN
        RAISE EXCEPTION 'Snapshot digest mismatch against canonical snapshot payload.' USING ERRCODE = '42501';
    END IF;

    v_calc_tb_digest := pg_catalog.encode(
        pg_catalog.sha256(
            pg_catalog.convert_to(
                public._canonical_json_text(
                    pg_catalog.jsonb_build_object(
                        'company', p_company_snapshot,
                        'template', p_template_snapshot
                    )
                ),
                'UTF8'
            )
        ),
        'hex'
    );
    IF v_calc_tb_digest <> pg_catalog.lower(COALESCE(p_template_branding_digest, '')) THEN
        RAISE EXCEPTION 'Template and branding digest mismatch against canonical payloads.' USING ERRCODE = '42501';
    END IF;

    -- Verify 12-field server-side HMAC-SHA256 attestation
    v_canon := pg_catalog.array_to_string(
        ARRAY[
            'wirequote:finalize:v1',
            pg_catalog.btrim(COALESCE(p_key_id, '')),
            pg_catalog.lower(p_company_id::text),
            pg_catalog.lower(p_quotation_id::text),
            p_expected_version::text,
            pg_catalog.lower(p_attempt_id::text),
            p_pdf_storage_path,
            p_docx_storage_path,
            pg_catalog.lower(COALESCE(p_pdf_sha256, '')),
            pg_catalog.lower(COALESCE(p_docx_sha256, '')),
            p_pdf_size_bytes::text,
            p_docx_size_bytes::text,
            pg_catalog.lower(v_calc_snapshot_digest),
            pg_catalog.lower(v_calc_tb_digest),
            p_expires_at_epoch::text
        ],
        E'\n'
    );

    IF NOT private._verify_attestation_hmac(p_key_id, v_canon, p_attestation_hmac) THEN
        RAISE EXCEPTION 'Invalid or forged document finalization attestation.' USING ERRCODE = '42501';
    END IF;

    -- Confirm uploaded artifacts exist in private quotation-documents bucket (integrity proven by backend download + HMAC)
    IF NOT EXISTS (
        SELECT 1
        FROM storage.objects o
        WHERE o.bucket_id = 'quotation-documents'
          AND o.name = p_pdf_storage_path
          AND (o.owner IS NULL OR o.owner = v_user_id)
    ) OR NOT EXISTS (
        SELECT 1
        FROM storage.objects o
        WHERE o.bucket_id = 'quotation-documents'
          AND o.name = p_docx_storage_path
          AND (o.owner IS NULL OR o.owner = v_user_id)
    ) THEN
        RAISE EXCEPTION 'Finalized PDF and DOCX artifacts must exist in private storage before issuance.'
            USING ERRCODE = '22023';
    END IF;

    -- Cross-check snapshot JSONB payloads against authoritative locked PostgreSQL rows
    SELECT COUNT(*)::integer INTO v_item_count
    FROM public.quotation_items qi
    WHERE qi.company_id = p_company_id AND qi.quotation_id = p_quotation_id;

    BEGIN
        IF (p_snapshot_payload->>'quotation_id')::uuid IS DISTINCT FROM v_existing.id
           OR (p_snapshot_payload->>'quotation_number') IS DISTINCT FROM v_existing.quotation_number
           OR (p_snapshot_payload->>'version')::integer IS DISTINCT FROM (v_existing.version + 1)
           OR (p_snapshot_payload->>'revision_number')::integer IS DISTINCT FROM v_existing.revision_number
           OR (p_snapshot_payload->>'currency_code') IS DISTINCT FROM v_existing.currency_code
           OR (p_snapshot_payload->>'status') IS DISTINCT FROM 'sent'
           OR COALESCE((p_snapshot_payload->>'is_finalized')::boolean, false) <> true
           OR pg_catalog.jsonb_typeof(p_snapshot_payload->'items') <> 'array'
           OR pg_catalog.jsonb_array_length(p_snapshot_payload->'items') <> v_item_count
           OR (p_snapshot_payload->>'gross_subtotal')::numeric(14, 2) IS DISTINCT FROM v_existing.gross_subtotal
           OR (p_snapshot_payload->>'item_discount_total')::numeric(14, 2) IS DISTINCT FROM v_existing.item_discount_total
           OR (p_snapshot_payload->>'net_before_quote_discount')::numeric(14, 2) IS DISTINCT FROM v_existing.net_before_quote_discount
           OR (p_snapshot_payload->>'quote_discount_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.quote_discount_amount
           OR (p_snapshot_payload->>'taxable_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.taxable_amount
           OR (p_snapshot_payload->>'tax_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.tax_amount
           OR (p_snapshot_payload->>'cgst_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.cgst_amount
           OR (p_snapshot_payload->>'sgst_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.sgst_amount
           OR (p_snapshot_payload->>'igst_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.igst_amount
           OR (p_snapshot_payload->>'grand_total')::numeric(14, 2) IS DISTINCT FROM v_existing.grand_total
           OR (p_snapshot_payload->>'requested_advance_type') IS DISTINCT FROM v_existing.requested_advance_type
           OR (p_snapshot_payload->>'requested_advance_value')::numeric(14, 2) IS DISTINCT FROM v_existing.requested_advance_value
           OR (p_snapshot_payload->>'requested_advance_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.requested_advance_amount
           OR (p_snapshot_payload->>'total_received')::numeric(14, 2) IS DISTINCT FROM v_existing.total_received
           OR (p_snapshot_payload->>'outstanding_balance')::numeric(14, 2) IS DISTINCT FROM v_existing.outstanding_balance
        THEN
            RAISE EXCEPTION 'Snapshot payload financial totals or identifiers do not match authoritative quotation state.'
                USING ERRCODE = '22023';
        END IF;

        IF (p_advance_balance_snapshot->>'currency_code') IS DISTINCT FROM v_existing.currency_code
           OR (p_advance_balance_snapshot->>'grand_total')::numeric(14, 2) IS DISTINCT FROM v_existing.grand_total
           OR (p_advance_balance_snapshot->>'requested_advance_type') IS DISTINCT FROM v_existing.requested_advance_type
           OR (p_advance_balance_snapshot->>'requested_advance_value')::numeric(14, 2) IS DISTINCT FROM v_existing.requested_advance_value
           OR (p_advance_balance_snapshot->>'requested_advance_amount')::numeric(14, 2) IS DISTINCT FROM v_existing.requested_advance_amount
           OR (p_advance_balance_snapshot->>'total_received')::numeric(14, 2) IS DISTINCT FROM v_existing.total_received
           OR (p_advance_balance_snapshot->>'outstanding_balance')::numeric(14, 2) IS DISTINCT FROM v_existing.outstanding_balance
        THEN
            RAISE EXCEPTION 'Advance/balance snapshot does not match authoritative quotation totals.'
                USING ERRCODE = '22023';
        END IF;

        IF (p_company_snapshot->>'id')::uuid IS DISTINCT FROM v_comp.id
           OR (p_company_snapshot->>'name') IS DISTINCT FROM v_comp.name
           OR (p_company_snapshot->>'logo_path') IS DISTINCT FROM v_comp.logo_path
        THEN
            RAISE EXCEPTION 'Company snapshot does not match active company record.' USING ERRCODE = '22023';
        END IF;

        IF (p_customer_snapshot->>'id')::uuid IS DISTINCT FROM v_existing.customer_id
           OR (p_customer_snapshot->>'name') IS DISTINCT FROM v_existing.customer_name_snapshot
        THEN
            RAISE EXCEPTION 'Customer snapshot does not match quotation customer snapshot.' USING ERRCODE = '22023';
        END IF;

        IF v_existing.template_id IS NOT NULL THEN
            SELECT * INTO v_tpl
            FROM public.quotation_document_templates t
            WHERE t.id = v_existing.template_id AND t.company_id = p_company_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Assigned document template missing for company.' USING ERRCODE = '23503';
            END IF;
            IF (p_template_snapshot->>'id')::uuid IS DISTINCT FROM v_tpl.id
               OR (p_template_snapshot->>'layout_key') IS DISTINCT FROM v_tpl.layout_key
               OR (p_template_snapshot->>'template_version')::integer IS DISTINCT FROM v_tpl.template_version
            THEN
                RAISE EXCEPTION 'Template snapshot does not match quotation assigned template.' USING ERRCODE = '22023';
            END IF;
        ELSIF (p_template_snapshot->>'id') IS NOT NULL THEN
            v_snap_tpl_id := (p_template_snapshot->>'id')::uuid;
            SELECT * INTO v_tpl
            FROM public.quotation_document_templates t
            WHERE t.id = v_snap_tpl_id AND t.company_id = p_company_id AND t.is_active = true;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Template snapshot references invalid or cross-tenant template.' USING ERRCODE = '23503';
            END IF;
        END IF;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION 'Malformed UUID, boolean, or numeric field inside snapshot payload.' USING ERRCODE = '22023';
    END;

    UPDATE public.quotation_finalization_attempts
    SET status = 'finalized'
    WHERE id = v_attempt.id;

    INSERT INTO public.quotation_document_snapshots (
        company_id,
        quotation_id,
        attempt_id,
        quotation_version,
        revision_number,
        quotation_number,
        snapshot_payload,
        template_snapshot,
        company_snapshot,
        customer_snapshot,
        advance_balance_snapshot,
        snapshot_digest,
        template_branding_digest,
        document_generator_version,
        pdf_storage_path,
        pdf_sha256,
        pdf_size_bytes,
        docx_storage_path,
        docx_sha256,
        docx_size_bytes,
        finalized_at,
        finalized_by
    )
    VALUES (
        p_company_id,
        p_quotation_id,
        p_attempt_id,
        v_existing.version + 1,
        v_existing.revision_number,
        v_existing.quotation_number,
        p_snapshot_payload,
        p_template_snapshot,
        p_company_snapshot,
        p_customer_snapshot,
        p_advance_balance_snapshot,
        v_calc_snapshot_digest,
        v_calc_tb_digest,
        pg_catalog.btrim(p_document_generator_version),
        p_pdf_storage_path,
        pg_catalog.lower(p_pdf_sha256),
        p_pdf_size_bytes,
        p_docx_storage_path,
        pg_catalog.lower(p_docx_sha256),
        p_docx_size_bytes,
        v_now,
        v_user_id
    );

    UPDATE public.quotations
    SET status = 'sent',
        is_finalized = true,
        finalized_at = v_now,
        finalized_by = v_user_id,
        sent_at = v_now,
        sent_by = v_user_id,
        version = v_existing.version + 1,
        updated_by = v_user_id
    WHERE id = p_quotation_id AND company_id = p_company_id
    RETURNING * INTO v_updated;

    -- Only supersede an unpaid open 'sent' parent revision once THIS revision is actually finalized
    IF v_existing.parent_quotation_id IS NOT NULL THEN
        SELECT * INTO v_parent
        FROM public.quotations p
        WHERE p.id = v_existing.parent_quotation_id
          AND p.company_id = p_company_id
        FOR UPDATE;

        IF FOUND AND v_parent.status = 'sent' AND v_parent.total_received = 0.00 THEN
            UPDATE public.quotations
            SET status = 'superseded',
                superseded_at = v_now,
                superseded_by = v_user_id,
                superseded_by_quotation_id = v_existing.id,
                version = v_parent.version + 1,
                updated_by = v_user_id
            WHERE id = v_parent.id AND company_id = p_company_id;

            PERFORM public._log_quotation_activity(
                p_company_id,
                v_parent.id,
                'quotation_superseded',
                v_user_id,
                jsonb_build_object(
                    'superseded_by_quotation_id', v_existing.id,
                    'new_revision_number', v_existing.revision_number
                )
            );
        END IF;
    END IF;

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        'quotation_finalized',
        v_user_id,
        jsonb_build_object(
            'quotation_number', v_updated.quotation_number,
            'version', v_updated.version,
            'pdf_sha256', pg_catalog.lower(p_pdf_sha256),
            'docx_sha256', pg_catalog.lower(p_docx_sha256),
            'document_generator_version', pg_catalog.btrim(p_document_generator_version)
        )
    );

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        'quotation_sent',
        v_user_id,
        jsonb_build_object(
            'quotation_number', v_updated.quotation_number,
            'version', v_updated.version,
            'delivery_mode', 'status_recorded_only'
        )
    );

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.finalize_and_issue_quotation(
    uuid, uuid, integer, uuid, bigint, text, text, text, text,
    jsonb, jsonb, jsonb, jsonb, jsonb, text, text, text, integer, text, text, integer
) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.finalize_and_issue_quotation(
    uuid, uuid, integer, uuid, bigint, text, text, text, text,
    jsonb, jsonb, jsonb, jsonb, jsonb, text, text, text, integer, text, text, integer
) TO authenticated;

COMMIT;
