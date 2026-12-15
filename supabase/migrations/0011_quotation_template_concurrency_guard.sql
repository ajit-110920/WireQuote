-- WireQuote Milestone 3.5 Security & Concurrency Hardening (Additive Migration)
-- Do NOT modify previously applied migration 0010_quotation_document_templates.sql.
-- Closes optimistic concurrency bypass when calling public.set_quotation_document_template
-- via direct PostgREST RPC without p_expected_version or with NULL/invalid p_expected_version.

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

    -- Require positive expected_version matching current row version (matches 0009 save_quotation_draft)
    IF p_expected_version IS NULL OR p_expected_version < 1 OR v_existing.version <> p_expected_version THEN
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
