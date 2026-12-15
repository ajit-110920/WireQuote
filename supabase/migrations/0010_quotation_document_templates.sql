-- Milestone 3.5 — Migration 0010: Quotation Document Templates, Branding Config & Asset Storage Policies
-- Apply order: after 0009_quotation_financial_integrity.sql.
-- Does NOT modify previously applied migrations 0001-0009.
--
-- Security & Architecture Goals:
--   1. Multi-tenant document template configurations (Classic Contractor, Modern Professional, Detailed BOQ)
--      with paper size, margins, brand colors, optional field toggles, header/footer text, and template_version.
--   2. Atomic default template switching and idempotent starter template bootstrapping via SECURITY DEFINER RPCs
--      with fixed search_path = '' and strict role enforcement.
--   3. Safe historical reproducibility: quotations.template_id + quotations.template_version with composite FK
--      to quotation_document_templates(company_id, id) and scoped RPC for active quotation template selection.
--   4. Private company-assets storage RLS widened safely from ('logo') to ('logo', 'letterhead', 'signature')
--      keeping bucket private and enforcing <company_uuid>/<folder>/<file> tenant boundaries.

BEGIN;

-- =============================================================================
-- 1. Quotation Document Templates Table
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_document_templates (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
    layout_key text NOT NULL CHECK (layout_key IN ('classic_contractor', 'modern_professional', 'detailed_boq')),
    description text CHECK (description IS NULL OR char_length(description) <= 500),
    is_default boolean NOT NULL DEFAULT false,
    is_active boolean NOT NULL DEFAULT true,
    template_version integer NOT NULL DEFAULT 1 CHECK (template_version >= 1),
    document_title text NOT NULL DEFAULT 'QUOTATION' CHECK (char_length(btrim(document_title)) BETWEEN 1 AND 80),
    paper_size text NOT NULL DEFAULT 'A4' CHECK (paper_size IN ('A4', 'LETTER')),
    primary_color text NOT NULL DEFAULT '#1E293B' CHECK (primary_color ~ '^#[0-9A-Fa-f]{6}$'),
    accent_color text NOT NULL DEFAULT '#B45309' CHECK (accent_color ~ '^#[0-9A-Fa-f]{6}$'),
    margin_top_mm numeric(4, 1) NOT NULL DEFAULT 16.0 CHECK (margin_top_mm BETWEEN 8.0 AND 40.0),
    margin_bottom_mm numeric(4, 1) NOT NULL DEFAULT 16.0 CHECK (margin_bottom_mm BETWEEN 8.0 AND 40.0),
    margin_left_mm numeric(4, 1) NOT NULL DEFAULT 14.0 CHECK (margin_left_mm BETWEEN 8.0 AND 35.0),
    margin_right_mm numeric(4, 1) NOT NULL DEFAULT 14.0 CHECK (margin_right_mm BETWEEN 8.0 AND 35.0),
    use_company_logo boolean NOT NULL DEFAULT true,
    letterhead_path text CHECK (
        letterhead_path IS NULL
        OR (
            letterhead_path NOT LIKE '%..%'
            AND letterhead_path ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/letterhead/[A-Za-z0-9._-]+$'
        )
    ),
    signature_path text CHECK (
        signature_path IS NULL
        OR (
            signature_path NOT LIKE '%..%'
            AND signature_path ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/signature/[A-Za-z0-9._-]+$'
        )
    ),
    header_text text CHECK (header_text IS NULL OR char_length(header_text) <= 500),
    footer_text text CHECK (footer_text IS NULL OR char_length(footer_text) <= 500),
    signatory_label text NOT NULL DEFAULT 'Authorized Signatory' CHECK (char_length(btrim(signatory_label)) BETWEEN 1 AND 120),
    signatory_name text CHECK (signatory_name IS NULL OR char_length(signatory_name) <= 120),
    show_customer_signature boolean NOT NULL DEFAULT false,
    customer_signatory_label text NOT NULL DEFAULT 'Customer Acceptance / Signature' CHECK (char_length(btrim(customer_signatory_label)) BETWEEN 1 AND 120),
    show_company_address boolean NOT NULL DEFAULT true,
    show_company_gstin boolean NOT NULL DEFAULT true,
    show_company_contact boolean NOT NULL DEFAULT true,
    show_hsn_sac boolean NOT NULL DEFAULT true,
    show_item_code boolean NOT NULL DEFAULT true,
    show_item_description boolean NOT NULL DEFAULT true,
    show_discount_column boolean NOT NULL DEFAULT true,
    show_gst_column boolean NOT NULL DEFAULT true,
    show_gst_breakup boolean NOT NULL DEFAULT true,
    show_amount_in_words boolean NOT NULL DEFAULT true,
    show_payment_terms boolean NOT NULL DEFAULT true,
    show_terms_and_conditions boolean NOT NULL DEFAULT true,
    show_customer_notes boolean NOT NULL DEFAULT true,
    show_signature_block boolean NOT NULL DEFAULT true,
    show_page_numbers boolean NOT NULL DEFAULT true,
    show_draft_watermark boolean NOT NULL DEFAULT true,
    default_payment_terms text CHECK (default_payment_terms IS NULL OR char_length(default_payment_terms) <= 2000),
    default_terms_and_conditions text CHECK (default_terms_and_conditions IS NULL OR char_length(default_terms_and_conditions) <= 5000),
    default_customer_notes text CHECK (default_customer_notes IS NULL OR char_length(default_customer_notes) <= 5000),
    created_by uuid NOT NULL REFERENCES auth.users(id),
    updated_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_quotation_document_templates_company_id UNIQUE (company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_quotation_document_templates_company_name
    ON public.quotation_document_templates (company_id, lower(btrim(name)));

CREATE UNIQUE INDEX IF NOT EXISTS uq_quotation_document_templates_default
    ON public.quotation_document_templates (company_id)
    WHERE is_default = true AND is_active = true;

CREATE INDEX IF NOT EXISTS idx_quotation_document_templates_company_active
    ON public.quotation_document_templates (company_id, is_active, is_default DESC, name ASC);

DROP TRIGGER IF EXISTS trg_quotation_document_templates_updated_at ON public.quotation_document_templates;
CREATE TRIGGER trg_quotation_document_templates_updated_at
    BEFORE UPDATE ON public.quotation_document_templates
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 2. Historical Template Linkage on public.quotations
-- =============================================================================
ALTER TABLE public.quotations
    ADD COLUMN IF NOT EXISTS template_version integer
    CHECK (template_version IS NULL OR template_version >= 1);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_quotations_company_document_template'
          AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT fk_quotations_company_document_template
            FOREIGN KEY (company_id, template_id)
            REFERENCES public.quotation_document_templates(company_id, id);
    END IF;
END $$;

-- =============================================================================
-- 3. Guard Trigger for quotation_document_templates
-- =============================================================================
CREATE OR REPLACE FUNCTION public.guard_quotation_document_template_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_prefix_text text;
BEGIN
    IF NEW.letterhead_path IS NOT NULL THEN
        v_prefix_text := split_part(NEW.letterhead_path, '/', 1);
        IF v_prefix_text <> NEW.company_id::text THEN
            RAISE EXCEPTION 'Letterhead storage path must belong to the same company.'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    IF NEW.signature_path IS NOT NULL THEN
        v_prefix_text := split_part(NEW.signature_path, '/', 1);
        IF v_prefix_text <> NEW.company_id::text THEN
            RAISE EXCEPTION 'Signature storage path must belong to the same company.'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    IF TG_OP = 'INSERT' THEN
        NEW.template_version := 1;
        IF v_user_id IS NOT NULL THEN
            NEW.created_by := v_user_id;
            NEW.updated_by := v_user_id;
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'Template ID is immutable.' USING ERRCODE = '42501';
    END IF;
    IF NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'Template company_id cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'Template created_by cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Template created_at cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF OLD.is_default = true AND NEW.is_active = false THEN
        RAISE EXCEPTION 'Select another active default template before archiving the active default template.'
            USING ERRCODE = '42501';
    END IF;

    IF v_user_id IS NOT NULL THEN
        NEW.updated_by := v_user_id;
    END IF;

    IF (
        NEW.name IS DISTINCT FROM OLD.name
        OR NEW.layout_key IS DISTINCT FROM OLD.layout_key
        OR NEW.document_title IS DISTINCT FROM OLD.document_title
        OR NEW.paper_size IS DISTINCT FROM OLD.paper_size
        OR NEW.primary_color IS DISTINCT FROM OLD.primary_color
        OR NEW.accent_color IS DISTINCT FROM OLD.accent_color
        OR NEW.margin_top_mm IS DISTINCT FROM OLD.margin_top_mm
        OR NEW.margin_bottom_mm IS DISTINCT FROM OLD.margin_bottom_mm
        OR NEW.margin_left_mm IS DISTINCT FROM OLD.margin_left_mm
        OR NEW.margin_right_mm IS DISTINCT FROM OLD.margin_right_mm
        OR NEW.use_company_logo IS DISTINCT FROM OLD.use_company_logo
        OR NEW.letterhead_path IS DISTINCT FROM OLD.letterhead_path
        OR NEW.signature_path IS DISTINCT FROM OLD.signature_path
        OR NEW.header_text IS DISTINCT FROM OLD.header_text
        OR NEW.footer_text IS DISTINCT FROM OLD.footer_text
        OR NEW.signatory_label IS DISTINCT FROM OLD.signatory_label
        OR NEW.signatory_name IS DISTINCT FROM OLD.signatory_name
        OR NEW.show_customer_signature IS DISTINCT FROM OLD.show_customer_signature
        OR NEW.customer_signatory_label IS DISTINCT FROM OLD.customer_signatory_label
        OR NEW.show_company_address IS DISTINCT FROM OLD.show_company_address
        OR NEW.show_company_gstin IS DISTINCT FROM OLD.show_company_gstin
        OR NEW.show_company_contact IS DISTINCT FROM OLD.show_company_contact
        OR NEW.show_hsn_sac IS DISTINCT FROM OLD.show_hsn_sac
        OR NEW.show_item_code IS DISTINCT FROM OLD.show_item_code
        OR NEW.show_item_description IS DISTINCT FROM OLD.show_item_description
        OR NEW.show_discount_column IS DISTINCT FROM OLD.show_discount_column
        OR NEW.show_gst_column IS DISTINCT FROM OLD.show_gst_column
        OR NEW.show_gst_breakup IS DISTINCT FROM OLD.show_gst_breakup
        OR NEW.show_amount_in_words IS DISTINCT FROM OLD.show_amount_in_words
        OR NEW.show_payment_terms IS DISTINCT FROM OLD.show_payment_terms
        OR NEW.show_terms_and_conditions IS DISTINCT FROM OLD.show_terms_and_conditions
        OR NEW.show_customer_notes IS DISTINCT FROM OLD.show_customer_notes
        OR NEW.show_signature_block IS DISTINCT FROM OLD.show_signature_block
        OR NEW.show_page_numbers IS DISTINCT FROM OLD.show_page_numbers
        OR NEW.show_draft_watermark IS DISTINCT FROM OLD.show_draft_watermark
        OR NEW.default_payment_terms IS DISTINCT FROM OLD.default_payment_terms
        OR NEW.default_terms_and_conditions IS DISTINCT FROM OLD.default_terms_and_conditions
        OR NEW.default_customer_notes IS DISTINCT FROM OLD.default_customer_notes
    ) THEN
        NEW.template_version := OLD.template_version + 1;
    ELSE
        NEW.template_version := OLD.template_version;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_quotation_document_template_changes() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_quotation_document_template_changes ON public.quotation_document_templates;
CREATE TRIGGER trg_guard_quotation_document_template_changes
    BEFORE INSERT OR UPDATE ON public.quotation_document_templates
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_quotation_document_template_changes();

-- =============================================================================
-- 4. Grants & Row Level Security
--    Column-scoped INSERT/UPDATE omits is_default and template_version so direct PostgREST
--    writes cannot bypass set_default_quotation_document_template() or spoof versions.
-- =============================================================================
REVOKE ALL ON TABLE public.quotation_document_templates FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_document_templates TO authenticated;
GRANT INSERT (
    company_id, name, layout_key, description, is_active, document_title, paper_size,
    primary_color, accent_color, margin_top_mm, margin_bottom_mm, margin_left_mm, margin_right_mm,
    use_company_logo, letterhead_path, signature_path, header_text, footer_text,
    signatory_label, signatory_name, show_customer_signature, customer_signatory_label,
    show_company_address, show_company_gstin, show_company_contact,
    show_hsn_sac, show_item_code, show_item_description, show_discount_column, show_gst_column,
    show_gst_breakup, show_amount_in_words, show_payment_terms, show_terms_and_conditions,
    show_customer_notes, show_signature_block, show_page_numbers, show_draft_watermark,
    default_payment_terms, default_terms_and_conditions, default_customer_notes,
    created_by, updated_by
) ON TABLE public.quotation_document_templates TO authenticated;
GRANT UPDATE (
    name, layout_key, description, is_active, document_title, paper_size,
    primary_color, accent_color, margin_top_mm, margin_bottom_mm, margin_left_mm, margin_right_mm,
    use_company_logo, letterhead_path, signature_path, header_text, footer_text,
    signatory_label, signatory_name, show_customer_signature, customer_signatory_label,
    show_company_address, show_company_gstin, show_company_contact,
    show_hsn_sac, show_item_code, show_item_description, show_discount_column, show_gst_column,
    show_gst_breakup, show_amount_in_words, show_payment_terms, show_terms_and_conditions,
    show_customer_notes, show_signature_block, show_page_numbers, show_draft_watermark,
    default_payment_terms, default_terms_and_conditions, default_customer_notes,
    updated_by
) ON TABLE public.quotation_document_templates TO authenticated;
GRANT ALL ON TABLE public.quotation_document_templates TO service_role;

ALTER TABLE public.quotation_document_templates ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS quotation_document_templates_select_member ON public.quotation_document_templates;
CREATE POLICY quotation_document_templates_select_member
    ON public.quotation_document_templates
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS quotation_document_templates_insert_admin ON public.quotation_document_templates;
CREATE POLICY quotation_document_templates_insert_admin
    ON public.quotation_document_templates
    FOR INSERT
    TO authenticated
    WITH CHECK (public.is_company_admin(company_id));

DROP POLICY IF EXISTS quotation_document_templates_update_admin ON public.quotation_document_templates;
CREATE POLICY quotation_document_templates_update_admin
    ON public.quotation_document_templates
    FOR UPDATE
    TO authenticated
    USING (public.is_company_admin(company_id))
    WITH CHECK (public.is_company_admin(company_id));

-- =============================================================================
-- 5. SECURITY DEFINER RPCs: Seed Starter Templates, Set Default, Select Quote Template
-- =============================================================================
CREATE OR REPLACE FUNCTION public.seed_default_quotation_document_templates(
    p_company_id uuid
)
RETURNS SETOF public.quotation_document_templates
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing_count integer;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Only members of this company may access document templates.'
            USING ERRCODE = '42501';
    END IF;

    PERFORM pg_advisory_xact_lock(hashtext('quotation_doc_templates:' || p_company_id::text));

    SELECT COUNT(*) INTO v_existing_count
    FROM public.quotation_document_templates qdt
    WHERE qdt.company_id = p_company_id;

    IF v_existing_count = 0 THEN
        INSERT INTO public.quotation_document_templates (
            company_id,
            name,
            layout_key,
            description,
            is_default,
            is_active,
            document_title,
            primary_color,
            accent_color,
            signatory_label,
            show_customer_signature,
            customer_signatory_label,
            show_hsn_sac,
            show_item_code,
            show_discount_column,
            show_gst_column,
            created_by,
            updated_by
        )
        VALUES
            (
                p_company_id,
                'Classic Contractor',
                'classic_contractor',
                'Compact Indian contractor sheet (No., Particulars, Qty., Rate, Amount) with GST summary and dual signatures.',
                true,
                true,
                'QUOTATION',
                '#1E293B',
                '#B45309',
                'Authorized Signatory',
                true,
                'Customer Signature',
                false,
                false,
                false,
                false,
                v_user_id,
                v_user_id
            ),
            (
                p_company_id,
                'Modern Professional',
                'modern_professional',
                'Clean contemporary accent header with two-column metadata cards and crisp financial summary.',
                false,
                true,
                'COMMERCIAL QUOTATION',
                '#0F172A',
                '#0284C7',
                'For & On Behalf Of',
                false,
                'Customer Acceptance / Signature',
                true,
                true,
                true,
                true,
                v_user_id,
                v_user_id
            ),
            (
                p_company_id,
                'Detailed BOQ',
                'detailed_boq',
                'Engineering Bill of Quantities grid emphasizing item codes, HSN/SAC codes, discounts, and line-level tax clarity.',
                false,
                true,
                'BILL OF QUANTITIES & QUOTATION',
                '#1E293B',
                '#047857',
                'Authorized Technical Signatory',
                false,
                'Customer Acceptance / Signature',
                true,
                true,
                true,
                true,
                v_user_id,
                v_user_id
            )
        ON CONFLICT DO NOTHING;
    END IF;

    RETURN QUERY
    SELECT qdt.*
    FROM public.quotation_document_templates qdt
    WHERE qdt.company_id = p_company_id
    ORDER BY qdt.is_active DESC, qdt.is_default DESC, qdt.name ASC;
END;
$$;

REVOKE ALL ON FUNCTION public.seed_default_quotation_document_templates(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.seed_default_quotation_document_templates(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.set_default_quotation_document_template(
    p_company_id uuid,
    p_template_id uuid
)
RETURNS public.quotation_document_templates
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_selected public.quotation_document_templates;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may set the default document template.'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_selected
    FROM public.quotation_document_templates
    WHERE id = p_template_id
      AND company_id = p_company_id
      AND is_active = true
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Active document template not found in this company.'
            USING ERRCODE = 'P0002';
    END IF;

    UPDATE public.quotation_document_templates
    SET is_default = false,
        updated_by = v_user_id
    WHERE company_id = p_company_id
      AND is_default = true
      AND id <> p_template_id;

    UPDATE public.quotation_document_templates
    SET is_default = true,
        updated_by = v_user_id
    WHERE id = p_template_id
      AND company_id = p_company_id
    RETURNING * INTO v_selected;

    RETURN v_selected;
END;
$$;

REVOKE ALL ON FUNCTION public.set_default_quotation_document_template(uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_default_quotation_document_template(uuid, uuid) TO authenticated;

DROP FUNCTION IF EXISTS public.set_quotation_document_template(uuid, uuid, uuid);

CREATE OR REPLACE FUNCTION public.set_quotation_document_template(
    p_company_id uuid,
    p_quotation_id uuid,
    p_template_id uuid,
    p_expected_version integer DEFAULT NULL
)
RETURNS public.quotations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_template public.quotation_document_templates;
    v_existing public.quotations;
    v_updated public.quotations;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Only authorized quotation editors may select a template for a quotation.'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_template
    FROM public.quotation_document_templates
    WHERE id = p_template_id
      AND company_id = p_company_id
      AND is_active = true;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Selected document template does not belong to the active company or is inactive.'
            USING ERRCODE = 'P0002';
    END IF;

    SELECT * INTO v_existing
    FROM public.quotations
    WHERE id = p_quotation_id
      AND company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found in this company.'
            USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.status <> 'draft' OR v_existing.is_active = false THEN
        RAISE EXCEPTION 'Only active draft quotations may change document templates.'
            USING ERRCODE = '42501';
    END IF;

    IF p_expected_version IS NOT NULL AND v_existing.version <> p_expected_version THEN
        RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
            p_expected_version, v_existing.version
            USING ERRCODE = '40001';
    END IF;

    UPDATE public.quotations
    SET template_id = v_template.id,
        template_version = v_template.template_version,
        version = v_existing.version + 1,
        updated_by = v_user_id
    WHERE id = p_quotation_id
      AND company_id = p_company_id
    RETURNING * INTO v_updated;

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.set_quotation_document_template(uuid, uuid, uuid, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_quotation_document_template(uuid, uuid, uuid, integer) TO authenticated;

-- =============================================================================
-- 6. Widen Private company-assets Storage RLS Safely for Letterheads & Signatures
-- =============================================================================
DROP POLICY IF EXISTS company_assets_select_member ON storage.objects;
CREATE POLICY company_assets_select_member
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] IN ('logo', 'letterhead', 'signature')
        AND public.is_company_member(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_insert_admin ON storage.objects;
CREATE POLICY company_assets_insert_admin
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] IN ('logo', 'letterhead', 'signature')
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_update_admin ON storage.objects;
CREATE POLICY company_assets_update_admin
    ON storage.objects
    FOR UPDATE
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] IN ('logo', 'letterhead', 'signature')
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    )
    WITH CHECK (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] IN ('logo', 'letterhead', 'signature')
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

DROP POLICY IF EXISTS company_assets_delete_admin ON storage.objects;
CREATE POLICY company_assets_delete_admin
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'company-assets'
        AND (storage.foldername(name))[1] ~ '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'
        AND (storage.foldername(name))[2] IN ('logo', 'letterhead', 'signature')
        AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
    );

COMMIT;
