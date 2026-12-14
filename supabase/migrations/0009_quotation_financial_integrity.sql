-- WireQuote Phase 3 Security & Integrity Hardening: Migration 0009 — Quotation Financial Integrity
-- Run AFTER reviewing audit_quotations_pre_0009.sql. Does NOT modify applied 0008_quotations.sql.
-- Security & Data-Integrity Architecture:
--   1. Revokes ALL direct INSERT and UPDATE privileges from authenticated across quotations,
--      quotation_sections, quotation_items, and quotation_internal_notes (SELECT remains RLS-governed).
--   2. Exposes narrowly scoped set_quotation_active_state(uuid, uuid, boolean) SECURITY DEFINER RPC
--      for owner/admin archive & restore instead of relying on session GUCs or direct table UPDATEs.
--   3. Strengthens save_quotation_draft() to recompute ALL financial line/header totals in PostgreSQL
--      numeric arithmetic cleanly, preserve historical customer snapshots on subsequent draft edits
--      unless customer_id changes or refresh_customer_snapshot=true, and enforce algebraic CHECKs.

BEGIN;

-- =============================================================================
-- 1. Enforce Algebraic Financial Reconciliation Constraints
-- =============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotation_items_line_math'
          AND conrelid = 'public.quotation_items'::regclass
    ) THEN
        ALTER TABLE public.quotation_items
            ADD CONSTRAINT chk_quotation_items_line_math CHECK (
                line_net_amount = line_gross - line_item_discount
                AND line_taxable_amount = line_net_amount - line_quote_discount
                AND line_total = line_taxable_amount + line_tax_amount
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_totals_math'
          AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_totals_math CHECK (
                net_before_quote_discount = gross_subtotal - item_discount_total
                AND taxable_amount = net_before_quote_discount - quote_discount_amount
                AND grand_total = taxable_amount + tax_amount
                AND (
                    (resolved_tax_supply = 'cgst_sgst' AND igst_amount = 0 AND cgst_amount + sgst_amount = tax_amount)
                    OR (resolved_tax_supply = 'igst' AND cgst_amount = 0 AND sgst_amount = 0 AND igst_amount = tax_amount)
                    OR (resolved_tax_supply = 'unassigned' AND cgst_amount = 0 AND sgst_amount = 0 AND igst_amount = 0)
                )
            );
    END IF;
END $$;

-- =============================================================================
-- 2. Revoke All Direct Client INSERT & UPDATE Grants on Quotation Tables
--    (Only SECURITY DEFINER RPCs with explicit authorization may mutate rows;
--     direct PostgREST SELECT remains governed strictly by existing RLS policies)
-- =============================================================================
REVOKE INSERT, UPDATE ON TABLE
    public.quotations,
    public.quotation_sections,
    public.quotation_items,
    public.quotation_internal_notes
FROM authenticated;

-- =============================================================================
-- 3. Narrowly Scoped Archive/Restore RPC (Owner & Admin Only, No Custom GUCs)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.set_quotation_active_state(
    p_company_id uuid,
    p_quotation_id uuid,
    p_is_active boolean
)
RETURNS public.quotations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_updated public.quotations;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may archive or restore quotations.'
            USING ERRCODE = '42501';
    END IF;

    IF p_is_active IS NULL THEN
        RAISE EXCEPTION 'p_is_active is required.' USING ERRCODE = '22023';
    END IF;

    UPDATE public.quotations
    SET is_active = p_is_active,
        updated_by = v_user_id
    WHERE id = p_quotation_id
      AND company_id = p_company_id
    RETURNING * INTO v_updated;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.set_quotation_active_state(uuid, uuid, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_quotation_active_state(uuid, uuid, boolean) TO authenticated;

-- =============================================================================
-- 4. Authoritative PostgreSQL Computation & Historical Snapshots in save_quotation_draft()
-- =============================================================================
CREATE OR REPLACE FUNCTION public.save_quotation_draft(
    p_company_id uuid,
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
    v_quote_id uuid;
    v_existing public.quotations;
    v_comp public.companies;
    v_cust public.customers;
    v_cfg public.quotation_number_configs;
    v_customer_id uuid;
    v_refresh_customer boolean := false;
    v_quote_date date;
    v_validity_date date;
    v_company_state text;
    v_place_of_supply text;
    v_gst_pricing_mode text;
    v_tax_mode text;
    v_resolved_supply text;
    v_qdisc_type text;
    v_qdisc_val numeric(14, 2);
    v_fy_key text;
    v_fy_label text;
    v_seq_num integer;
    v_quote_number text;
    v_new_version integer;
    v_section jsonb;
    v_sec_id uuid;
    v_sec_ids uuid[] := '{}'::uuid[];
    v_item jsonb;
    v_idx integer := 0;
    v_item_type text;
    v_mat_id uuid;
    v_srv_id uuid;
    v_item_sec_id uuid;
    v_item_name text;
    v_qty numeric(12, 3);
    v_rate numeric(14, 2);
    v_idisc_type text;
    v_idisc_val numeric(14, 2);
    v_tax_treatment text;
    v_gst_rate numeric(5, 2);
    v_raw_extended numeric(14, 2);
    v_raw_disc numeric(14, 2);
    v_net_raw numeric(14, 2);
    v_divisor numeric;
    v_line_gross numeric(14, 2);
    v_line_item_disc numeric(14, 2);
    v_line_net numeric(14, 2);
    v_gross_subtotal numeric(14, 2) := 0.00;
    v_item_discount_total numeric(14, 2) := 0.00;
    v_net_before_qdisc numeric(14, 2) := 0.00;
    v_taxable_net_sum numeric(14, 2) := 0.00;
    v_qdisc_amount numeric(14, 2) := 0.00;
    v_use_taxable_only boolean := false;
    v_eligible_sum numeric(14, 2) := 0.00;
    v_pre_items jsonb[] := '{}'::jsonb[];
    v_qdisc_alloc numeric(14, 2)[];
    v_alloc_sum numeric(14, 2) := 0.00;
    v_leftover_cents integer := 0;
    v_progressed boolean := false;
    v_rec record;
    v_line_qdisc numeric(14, 2);
    v_line_taxable numeric(14, 2);
    v_line_tax numeric(14, 2);
    v_line_total numeric(14, 2);
    v_taxable_amount numeric(14, 2) := 0.00;
    v_tax_amount numeric(14, 2) := 0.00;
    v_cgst_amount numeric(14, 2) := 0.00;
    v_sgst_amount numeric(14, 2) := 0.00;
    v_igst_amount numeric(14, 2) := 0.00;
    v_grand_total numeric(14, 2) := 0.00;
    v_norm_c_state text;
    v_norm_p_state text;
    v_clean_notes text := NULLIF(btrim(COALESCE(p_internal_notes, '')), '');
    -- Historical customer snapshot variables
    v_snap_type text;
    v_snap_name text;
    v_snap_business text;
    v_snap_contact text;
    v_snap_email text;
    v_snap_phone text;
    v_snap_billing text;
    v_snap_site text;
    v_snap_city text;
    v_snap_state text;
    v_snap_postal text;
    v_snap_country text;
    v_snap_tax_id text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners, admins, and estimators can save quotations.'
            USING ERRCODE = '42501';
    END IF;

    IF p_header IS NULL OR jsonb_typeof(p_header) <> 'object' THEN
        RAISE EXCEPTION 'p_header must be a JSON object.' USING ERRCODE = '22023';
    END IF;
    IF p_sections IS NULL OR jsonb_typeof(p_sections) <> 'array' THEN
        RAISE EXCEPTION 'p_sections must be a JSON array.' USING ERRCODE = '22023';
    END IF;
    IF p_items IS NULL OR jsonb_typeof(p_items) <> 'array' THEN
        RAISE EXCEPTION 'p_items must be a JSON array.' USING ERRCODE = '22023';
    END IF;
    IF jsonb_array_length(p_sections) > 100 OR jsonb_array_length(p_items) > 500 THEN
        RAISE EXCEPTION 'Quotation section/item limit exceeded.' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_comp FROM public.companies WHERE id = p_company_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Company not found.' USING ERRCODE = 'P0002';
    END IF;

    IF NULLIF(btrim(COALESCE(p_header->>'title', '')), '') IS NULL THEN
        RAISE EXCEPTION 'Quotation title cannot be blank.' USING ERRCODE = '22023';
    END IF;

    BEGIN
        v_customer_id := (p_header->>'customer_id')::uuid;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION 'Invalid customer_id.' USING ERRCODE = '22023';
    END;

    SELECT * INTO v_cust
    FROM public.customers c
    WHERE c.id = v_customer_id
      AND c.company_id = p_company_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Selected customer does not belong to the active company.'
            USING ERRCODE = '23503';
    END IF;

    v_refresh_customer := COALESCE((p_header->>'refresh_customer_snapshot')::boolean, false);
    v_quote_date := COALESCE(NULLIF(p_header->>'quotation_date', '')::date, timezone('utc', now())::date);
    v_validity_date := NULLIF(p_header->>'validity_date', '')::date;
    IF v_validity_date IS NOT NULL AND v_validity_date < v_quote_date THEN
        RAISE EXCEPTION 'Validity date cannot be earlier than quotation date.' USING ERRCODE = '22023';
    END IF;

    v_company_state := NULLIF(btrim(COALESCE(p_header->>'company_state', '')), '');
    v_place_of_supply := NULLIF(btrim(COALESCE(p_header->>'place_of_supply_state', '')), '');

    v_gst_pricing_mode := COALESCE(NULLIF(p_header->>'gst_pricing_mode', ''), 'exclusive');
    IF v_gst_pricing_mode NOT IN ('exclusive', 'inclusive') THEN
        RAISE EXCEPTION 'Invalid gst_pricing_mode.' USING ERRCODE = '22023';
    END IF;

    v_tax_mode := COALESCE(NULLIF(p_header->>'tax_mode', ''), 'auto');
    IF v_tax_mode NOT IN ('auto', 'cgst_sgst', 'igst') THEN
        RAISE EXCEPTION 'Invalid tax_mode.' USING ERRCODE = '22023';
    END IF;

    v_qdisc_type := COALESCE(NULLIF(p_header->>'discount_type', ''), 'none');
    IF v_qdisc_type NOT IN ('none', 'percentage', 'fixed') THEN
        RAISE EXCEPTION 'Invalid quotation discount_type.' USING ERRCODE = '22023';
    END IF;
    v_qdisc_val := round(COALESCE(NULLIF(btrim(COALESCE(p_header->>'discount_value', '')), '')::numeric, 0.00), 2);
    IF v_qdisc_val < 0 THEN
        RAISE EXCEPTION 'Quotation discount value cannot be negative.' USING ERRCODE = '22023';
    END IF;
    IF v_qdisc_type = 'none' THEN
        v_qdisc_val := 0.00;
    ELSIF v_qdisc_type = 'percentage' AND v_qdisc_val > 100.00 THEN
        RAISE EXCEPTION 'Quotation percentage discount cannot exceed 100%%.' USING ERRCODE = '22023';
    END IF;

    -- Validate all sections first
    v_idx := 0;
    FOR v_section IN SELECT value FROM jsonb_array_elements(p_sections) AS t(value)
    LOOP
        v_idx := v_idx + 1;
        IF NULLIF(btrim(COALESCE(v_section->>'title', '')), '') IS NULL THEN
            RAISE EXCEPTION 'Section % title cannot be blank.', v_idx USING ERRCODE = '22023';
        END IF;
        v_sec_id := COALESCE(NULLIF(v_section->>'id', '')::uuid, gen_random_uuid());
        v_sec_ids := array_append(v_sec_ids, v_sec_id);
    END LOOP;

    -- Step 1 & 2: Compute authoritative line bases (ignoring any client-supplied totals)
    v_idx := 0;
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_items) AS t(value)
    LOOP
        v_idx := v_idx + 1;
        v_item_name := NULLIF(btrim(COALESCE(v_item->>'name', '')), '');
        IF v_item_name IS NULL THEN
            RAISE EXCEPTION 'Line % item name cannot be blank.', v_idx USING ERRCODE = '22023';
        END IF;

        v_item_type := COALESCE(NULLIF(v_item->>'item_type', ''), 'custom');
        IF v_item_type NOT IN ('material', 'service', 'custom') THEN
            RAISE EXCEPTION 'Invalid item_type on line %.', v_idx USING ERRCODE = '22023';
        END IF;

        v_mat_id := NULLIF(v_item->>'material_id', '')::uuid;
        v_srv_id := NULLIF(v_item->>'service_id', '')::uuid;
        IF v_item_type = 'material' AND v_srv_id IS NOT NULL THEN
            RAISE EXCEPTION 'Material item cannot reference service_id.' USING ERRCODE = '22023';
        ELSIF v_item_type = 'service' AND v_mat_id IS NOT NULL THEN
            RAISE EXCEPTION 'Service item cannot reference material_id.' USING ERRCODE = '22023';
        ELSIF v_item_type = 'custom' AND (v_mat_id IS NOT NULL OR v_srv_id IS NOT NULL) THEN
            RAISE EXCEPTION 'Custom item cannot reference material_id or service_id.' USING ERRCODE = '22023';
        END IF;

        IF v_mat_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM public.materials m WHERE m.id = v_mat_id AND m.company_id = p_company_id
        ) THEN
            RAISE EXCEPTION 'Referenced material on line % does not belong to the active company.', v_idx
                USING ERRCODE = '23503';
        END IF;

        IF v_srv_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM public.services s WHERE s.id = v_srv_id AND s.company_id = p_company_id
        ) THEN
            RAISE EXCEPTION 'Referenced service on line % does not belong to the active company.', v_idx
                USING ERRCODE = '23503';
        END IF;

        v_item_sec_id := NULLIF(v_item->>'section_id', '')::uuid;
        IF v_item_sec_id IS NOT NULL AND NOT (v_item_sec_id = ANY(v_sec_ids)) THEN
            RAISE EXCEPTION 'Line % references unknown section.', v_idx USING ERRCODE = '22023';
        END IF;

        v_qty := round(COALESCE((v_item->>'quantity')::numeric, 0), 3);
        IF v_qty <= 0 THEN
            RAISE EXCEPTION 'Line % quantity must be greater than zero.', v_idx USING ERRCODE = '22023';
        END IF;

        v_rate := round(COALESCE((v_item->>'unit_price')::numeric, -1), 2);
        IF v_rate < 0 THEN
            RAISE EXCEPTION 'Line % unit_price cannot be negative.', v_idx USING ERRCODE = '22023';
        END IF;

        v_idisc_type := COALESCE(NULLIF(v_item->>'discount_type', ''), 'none');
        IF v_idisc_type NOT IN ('none', 'percentage', 'fixed') THEN
            RAISE EXCEPTION 'Line % invalid discount_type.', v_idx USING ERRCODE = '22023';
        END IF;
        v_idisc_val := CASE
            WHEN v_idisc_type = 'none' THEN 0.00
            ELSE round(COALESCE(NULLIF(btrim(COALESCE(v_item->>'discount_value', '')), '')::numeric, 0.00), 2)
        END;
        IF v_idisc_val < 0 THEN
            RAISE EXCEPTION 'Line % discount_value cannot be negative.', v_idx USING ERRCODE = '22023';
        END IF;
        IF v_idisc_type = 'percentage' AND v_idisc_val > 100.00 THEN
            RAISE EXCEPTION 'Line % percentage discount cannot exceed 100%%.', v_idx USING ERRCODE = '22023';
        END IF;

        v_tax_treatment := COALESCE(NULLIF(v_item->>'tax_treatment', ''), 'taxable');
        IF v_tax_treatment NOT IN ('taxable', 'zero_rated', 'exempt') THEN
            RAISE EXCEPTION 'Line % invalid tax_treatment.', v_idx USING ERRCODE = '22023';
        END IF;
        v_gst_rate := round(COALESCE(NULLIF(btrim(COALESCE(v_item->>'gst_rate', '')), '')::numeric, 0.00), 2);
        IF v_gst_rate < 0 OR v_gst_rate > 100.00 THEN
            RAISE EXCEPTION 'Line % gst_rate must be between 0 and 100.', v_idx USING ERRCODE = '22023';
        END IF;
        IF v_tax_treatment <> 'taxable' AND v_gst_rate <> 0.00 THEN
            RAISE EXCEPTION 'Zero-rated and exempt items must use 0.00%% GST.' USING ERRCODE = '22023';
        END IF;
        IF v_tax_treatment <> 'taxable' THEN
            v_gst_rate := 0.00;
        END IF;

        v_raw_extended := round(v_qty * v_rate, 2);
        IF v_idisc_type = 'none' THEN
            v_raw_disc := 0.00;
        ELSIF v_idisc_type = 'percentage' THEN
            v_raw_disc := round((v_raw_extended * v_idisc_val) / 100.0, 2);
        ELSE
            IF v_idisc_val > v_raw_extended THEN
                RAISE EXCEPTION 'Line % fixed discount exceeds extended line total.', v_idx USING ERRCODE = '22023';
            END IF;
            v_raw_disc := v_idisc_val;
        END IF;

        v_net_raw := v_raw_extended - v_raw_disc;
        IF v_gst_pricing_mode = 'inclusive' AND v_gst_rate > 0 THEN
            v_divisor := 1.0 + (v_gst_rate / 100.0);
            v_line_gross := round(v_raw_extended / v_divisor, 2);
            v_line_net := LEAST(v_line_gross, round(v_net_raw / v_divisor, 2));
            v_line_item_disc := v_line_gross - v_line_net;
        ELSE
            v_line_gross := v_raw_extended;
            v_line_item_disc := v_raw_disc;
            v_line_net := v_net_raw;
        END IF;

        v_gross_subtotal := v_gross_subtotal + v_line_gross;
        v_item_discount_total := v_item_discount_total + v_line_item_disc;
        v_net_before_qdisc := v_net_before_qdisc + v_line_net;
        IF v_tax_treatment = 'taxable' AND v_line_net > 0 THEN
            v_taxable_net_sum := v_taxable_net_sum + v_line_net;
        END IF;

        v_pre_items := array_append(
            v_pre_items,
            jsonb_build_object(
                'id', COALESCE(NULLIF(v_item->>'id', '')::uuid, gen_random_uuid()),
                'section_id', v_item_sec_id,
                'item_type', v_item_type,
                'material_id', v_mat_id,
                'service_id', v_srv_id,
                'item_code', NULLIF(btrim(COALESCE(v_item->>'item_code', '')), ''),
                'name', v_item_name,
                'description', NULLIF(btrim(COALESCE(v_item->>'description', '')), ''),
                'hsn_sac_code', NULLIF(btrim(COALESCE(v_item->>'hsn_sac_code', '')), ''),
                'unit_name', COALESCE(NULLIF(btrim(COALESCE(v_item->>'unit_name', '')), ''), 'Nos'),
                'unit_symbol', NULLIF(btrim(COALESCE(v_item->>'unit_symbol', '')), ''),
                'quantity', v_qty,
                'unit_price', v_rate,
                'discount_type', v_idisc_type,
                'discount_value', v_idisc_val,
                'tax_treatment', v_tax_treatment,
                'gst_rate', v_gst_rate,
                'line_gross', v_line_gross,
                'line_item_discount', v_line_item_disc,
                'line_net_amount', v_line_net,
                'sort_order', v_idx - 1
            )
        );
    END LOOP;

    -- Step 3: Quotation-Level Discount & Proportional Mixed-GST Allocation
    IF v_qdisc_type = 'none' OR v_net_before_qdisc = 0.00 THEN
        v_qdisc_amount := 0.00;
    ELSIF v_qdisc_type = 'percentage' THEN
        v_qdisc_amount := round((v_net_before_qdisc * v_qdisc_val) / 100.0, 2);
    ELSE
        IF v_qdisc_val > v_net_before_qdisc THEN
            RAISE EXCEPTION 'Quotation fixed discount exceeds net subtotal.' USING ERRCODE = '22023';
        END IF;
        v_qdisc_amount := v_qdisc_val;
    END IF;

    v_use_taxable_only := (v_taxable_net_sum > 0.00 AND v_qdisc_amount <= v_taxable_net_sum);
    v_eligible_sum := CASE WHEN v_use_taxable_only THEN v_taxable_net_sum ELSE v_net_before_qdisc END;

    IF array_length(v_pre_items, 1) IS NOT NULL THEN
        v_qdisc_alloc := array_fill(0.00::numeric(14, 2), ARRAY[array_length(v_pre_items, 1)]);

        IF v_qdisc_amount > 0.00 AND v_eligible_sum > 0.00 THEN
            FOR v_idx IN 1 .. array_length(v_pre_items, 1) LOOP
                v_line_net := (v_pre_items[v_idx]->>'line_net_amount')::numeric(14, 2);
                v_tax_treatment := v_pre_items[v_idx]->>'tax_treatment';
                IF v_line_net > 0 AND (NOT v_use_taxable_only OR v_tax_treatment = 'taxable') THEN
                    v_qdisc_alloc[v_idx] := LEAST(
                        v_line_net,
                        (floor(((v_qdisc_amount * v_line_net) / v_eligible_sum) * 100.0) / 100.0)::numeric(14, 2)
                    );
                    v_alloc_sum := v_alloc_sum + v_qdisc_alloc[v_idx];
                END IF;
            END LOOP;

            v_leftover_cents := round((v_qdisc_amount - v_alloc_sum) * 100.0)::integer;
            WHILE v_leftover_cents > 0 LOOP
                v_progressed := false;
                FOR v_rec IN
                    SELECT
                        t.pos,
                        (t.obj->>'line_net_amount')::numeric(14, 2) AS net_amt,
                        (((v_qdisc_amount * (t.obj->>'line_net_amount')::numeric(14, 2)) / v_eligible_sum)
                         - v_qdisc_alloc[t.pos]) AS rem
                    FROM unnest(v_pre_items) WITH ORDINALITY AS t(obj, pos)
                    WHERE (t.obj->>'line_net_amount')::numeric(14, 2) > 0
                      AND (NOT v_use_taxable_only OR (t.obj->>'tax_treatment') = 'taxable')
                    ORDER BY rem DESC, t.pos ASC
                LOOP
                    EXIT WHEN v_leftover_cents <= 0;
                    IF v_qdisc_alloc[v_rec.pos] + 0.01 <= v_rec.net_amt THEN
                        v_qdisc_alloc[v_rec.pos] := v_qdisc_alloc[v_rec.pos] + 0.01;
                        v_leftover_cents := v_leftover_cents - 1;
                        v_progressed := true;
                    END IF;
                END LOOP;
                EXIT WHEN NOT v_progressed;
            END LOOP;
        END IF;

        -- Step 4: Final Line Totals & Header Summary Reconciliation
        FOR v_idx IN 1 .. array_length(v_pre_items, 1) LOOP
            v_line_net := (v_pre_items[v_idx]->>'line_net_amount')::numeric(14, 2);
            v_gst_rate := (v_pre_items[v_idx]->>'gst_rate')::numeric(5, 2);
            v_tax_treatment := v_pre_items[v_idx]->>'tax_treatment';
            v_line_qdisc := v_qdisc_alloc[v_idx];
            v_line_taxable := v_line_net - v_line_qdisc;
            v_line_tax := CASE
                WHEN v_tax_treatment <> 'taxable' OR v_gst_rate = 0.00 THEN 0.00
                ELSE round((v_line_taxable * v_gst_rate) / 100.0, 2)
            END;
            v_line_total := v_line_taxable + v_line_tax;

            v_taxable_amount := v_taxable_amount + v_line_taxable;
            v_tax_amount := v_tax_amount + v_line_tax;

            v_pre_items[v_idx] := v_pre_items[v_idx] || jsonb_build_object(
                'line_quote_discount', v_line_qdisc,
                'line_taxable_amount', v_line_taxable,
                'line_tax_amount', v_line_tax,
                'line_total', v_line_total
            );
        END LOOP;
    END IF;

    IF p_quotation_id IS NULL THEN
        -- New draft: capture customer snapshot authoritatively & compute place of supply from customer state if unset
        v_snap_type := v_cust.customer_type;
        v_snap_name := v_cust.name;
        v_snap_business := v_cust.business_name;
        v_snap_contact := v_cust.contact_person;
        v_snap_email := v_cust.email;
        v_snap_phone := v_cust.phone;
        v_snap_billing := v_cust.billing_address;
        v_snap_site := v_cust.site_address;
        v_snap_city := v_cust.city;
        v_snap_state := v_cust.state;
        v_snap_postal := v_cust.postal_code;
        v_snap_country := v_cust.country;
        v_snap_tax_id := v_cust.tax_id;
        v_place_of_supply := COALESCE(v_place_of_supply, NULLIF(btrim(COALESCE(v_cust.state, '')), ''));
    ELSE
        SELECT * INTO v_existing
        FROM public.quotations q
        WHERE q.id = p_quotation_id AND q.company_id = p_company_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
        END IF;
        IF p_expected_version IS NULL OR v_existing.version <> p_expected_version THEN
            RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
                p_expected_version, v_existing.version
                USING ERRCODE = '40001';
        END IF;
        IF v_existing.status <> 'draft' OR v_existing.is_active = false THEN
            RAISE EXCEPTION 'Only active draft quotations can be modified.' USING ERRCODE = '42501';
        END IF;

        -- Preserve existing historical customer snapshot unless customer changed or explicit refresh requested
        IF v_customer_id <> v_existing.customer_id OR v_refresh_customer THEN
            v_snap_type := v_cust.customer_type;
            v_snap_name := v_cust.name;
            v_snap_business := v_cust.business_name;
            v_snap_contact := v_cust.contact_person;
            v_snap_email := v_cust.email;
            v_snap_phone := v_cust.phone;
            v_snap_billing := v_cust.billing_address;
            v_snap_site := v_cust.site_address;
            v_snap_city := v_cust.city;
            v_snap_state := v_cust.state;
            v_snap_postal := v_cust.postal_code;
            v_snap_country := v_cust.country;
            v_snap_tax_id := v_cust.tax_id;
            v_place_of_supply := COALESCE(v_place_of_supply, NULLIF(btrim(COALESCE(v_cust.state, '')), ''));
        ELSE
            v_snap_type := v_existing.customer_type_snapshot;
            v_snap_name := v_existing.customer_name_snapshot;
            v_snap_business := v_existing.customer_business_name_snapshot;
            v_snap_contact := v_existing.customer_contact_person_snapshot;
            v_snap_email := v_existing.customer_email_snapshot;
            v_snap_phone := v_existing.customer_phone_snapshot;
            v_snap_billing := v_existing.customer_billing_address_snapshot;
            v_snap_site := v_existing.customer_site_address_snapshot;
            v_snap_city := v_existing.customer_city_snapshot;
            v_snap_state := v_existing.customer_state_snapshot;
            v_snap_postal := v_existing.customer_postal_code_snapshot;
            v_snap_country := v_existing.customer_country_snapshot;
            v_snap_tax_id := v_existing.customer_tax_id_snapshot;
            v_place_of_supply := COALESCE(v_place_of_supply, NULLIF(btrim(COALESCE(v_snap_state, '')), ''));
        END IF;
    END IF;

    v_norm_c_state := regexp_replace(lower(COALESCE(v_company_state, '')), '\s+', ' ', 'g');
    v_norm_p_state := regexp_replace(lower(COALESCE(v_place_of_supply, '')), '\s+', ' ', 'g');
    IF v_tax_mode = 'cgst_sgst' THEN
        v_resolved_supply := 'cgst_sgst';
    ELSIF v_tax_mode = 'igst' THEN
        v_resolved_supply := 'igst';
    ELSIF v_norm_c_state <> '' AND v_norm_p_state <> '' THEN
        v_resolved_supply := CASE WHEN v_norm_c_state = v_norm_p_state THEN 'cgst_sgst' ELSE 'igst' END;
    ELSE
        v_resolved_supply := 'unassigned';
    END IF;

    v_grand_total := v_taxable_amount + v_tax_amount;
    IF v_resolved_supply = 'cgst_sgst' THEN
        v_cgst_amount := round(v_tax_amount / 2.0, 2);
        v_sgst_amount := v_tax_amount - v_cgst_amount;
        v_igst_amount := 0.00;
    ELSIF v_resolved_supply = 'igst' THEN
        v_igst_amount := v_tax_amount;
    END IF;

    IF p_quotation_id IS NULL THEN
        INSERT INTO public.quotation_number_configs (
            company_id, prefix, separator, use_financial_year,
            financial_year_format, sequence_padding, starting_number, updated_by
        )
        VALUES (
            p_company_id, COALESCE(NULLIF(btrim(v_comp.quote_prefix), ''), 'WQ-'), '-', true,
            'YY-YY', 4, 1, v_user_id
        )
        ON CONFLICT (company_id) DO NOTHING;

        SELECT * INTO v_cfg
        FROM public.quotation_number_configs qnc
        WHERE qnc.company_id = p_company_id;

        IF v_cfg.use_financial_year THEN
            v_fy_label := public.compute_quotation_financial_year(v_quote_date, v_cfg.financial_year_format);
            v_fy_key := v_fy_label;
        ELSE
            v_fy_label := NULL;
            v_fy_key := 'ALL';
        END IF;

        INSERT INTO public.quotation_number_sequences (company_id, financial_year_key, last_number)
        VALUES (p_company_id, v_fy_key, v_cfg.starting_number)
        ON CONFLICT (company_id, financial_year_key) DO UPDATE
        SET last_number = GREATEST(public.quotation_number_sequences.last_number + 1, v_cfg.starting_number),
            updated_at = timezone('utc', now())
        RETURNING last_number INTO v_seq_num;

        v_quote_number := public.format_quotation_number(
            v_cfg.prefix, v_cfg.separator, v_fy_label, v_cfg.use_financial_year, v_cfg.sequence_padding, v_seq_num
        );
        v_new_version := 1;

        INSERT INTO public.quotations (
            company_id, customer_id, quotation_number, financial_year, sequence_number,
            status, version, source_type, title, project_name, reference_number,
            quotation_date, validity_date, currency_code,
            customer_type_snapshot, customer_name_snapshot, customer_business_name_snapshot,
            customer_contact_person_snapshot, customer_email_snapshot, customer_phone_snapshot,
            customer_billing_address_snapshot, customer_site_address_snapshot,
            customer_city_snapshot, customer_state_snapshot, customer_postal_code_snapshot,
            customer_country_snapshot, customer_tax_id_snapshot,
            company_state, place_of_supply_state, gst_pricing_mode, tax_mode, resolved_tax_supply,
            discount_type, discount_value, gross_subtotal, item_discount_total,
            net_before_quote_discount, quote_discount_amount, taxable_amount,
            tax_amount, cgst_amount, sgst_amount, igst_amount, grand_total,
            payment_terms, terms_and_conditions, customer_notes,
            created_by, updated_by
        )
        VALUES (
            p_company_id, v_customer_id, v_quote_number, v_fy_label, v_seq_num,
            'draft', 1, 'manual', btrim(p_header->>'title'),
            NULLIF(btrim(COALESCE(p_header->>'project_name', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'reference_number', '')), ''),
            v_quote_date, v_validity_date, v_comp.currency_code,
            v_snap_type, v_snap_name, v_snap_business,
            v_snap_contact, v_snap_email, v_snap_phone,
            v_snap_billing, v_snap_site,
            v_snap_city, v_snap_state, v_snap_postal,
            v_snap_country, v_snap_tax_id,
            v_company_state, v_place_of_supply, v_gst_pricing_mode, v_tax_mode, v_resolved_supply,
            v_qdisc_type, v_qdisc_val, v_gross_subtotal, v_item_discount_total,
            v_net_before_qdisc, v_qdisc_amount, v_taxable_amount,
            v_tax_amount, v_cgst_amount, v_sgst_amount, v_igst_amount, v_grand_total,
            NULLIF(btrim(COALESCE(p_header->>'payment_terms', '')), ''),
            COALESCE(NULLIF(btrim(COALESCE(p_header->>'terms_and_conditions', '')), ''), v_comp.terms_and_conditions),
            NULLIF(btrim(COALESCE(p_header->>'customer_notes', '')), ''),
            v_user_id, v_user_id
        )
        RETURNING id INTO v_quote_id;
    ELSE
        v_quote_id := v_existing.id;
        v_quote_number := v_existing.quotation_number;
        v_new_version := v_existing.version + 1;

        UPDATE public.quotations
        SET customer_id = v_customer_id,
            version = v_new_version,
            title = btrim(p_header->>'title'),
            project_name = NULLIF(btrim(COALESCE(p_header->>'project_name', '')), ''),
            reference_number = NULLIF(btrim(COALESCE(p_header->>'reference_number', '')), ''),
            quotation_date = v_quote_date,
            validity_date = v_validity_date,
            currency_code = v_comp.currency_code,
            customer_type_snapshot = v_snap_type,
            customer_name_snapshot = v_snap_name,
            customer_business_name_snapshot = v_snap_business,
            customer_contact_person_snapshot = v_snap_contact,
            customer_email_snapshot = v_snap_email,
            customer_phone_snapshot = v_snap_phone,
            customer_billing_address_snapshot = v_snap_billing,
            customer_site_address_snapshot = v_snap_site,
            customer_city_snapshot = v_snap_city,
            customer_state_snapshot = v_snap_state,
            customer_postal_code_snapshot = v_snap_postal,
            customer_country_snapshot = v_snap_country,
            customer_tax_id_snapshot = v_snap_tax_id,
            company_state = v_company_state,
            place_of_supply_state = v_place_of_supply,
            gst_pricing_mode = v_gst_pricing_mode,
            tax_mode = v_tax_mode,
            resolved_tax_supply = v_resolved_supply,
            discount_type = v_qdisc_type,
            discount_value = v_qdisc_val,
            gross_subtotal = v_gross_subtotal,
            item_discount_total = v_item_discount_total,
            net_before_quote_discount = v_net_before_qdisc,
            quote_discount_amount = v_qdisc_amount,
            taxable_amount = v_taxable_amount,
            tax_amount = v_tax_amount,
            cgst_amount = v_cgst_amount,
            sgst_amount = v_sgst_amount,
            igst_amount = v_igst_amount,
            grand_total = v_grand_total,
            payment_terms = NULLIF(btrim(COALESCE(p_header->>'payment_terms', '')), ''),
            terms_and_conditions = NULLIF(btrim(COALESCE(p_header->>'terms_and_conditions', '')), ''),
            customer_notes = NULLIF(btrim(COALESCE(p_header->>'customer_notes', '')), ''),
            updated_by = v_user_id
        WHERE id = v_quote_id AND company_id = p_company_id;

        DELETE FROM public.quotation_items WHERE company_id = p_company_id AND quotation_id = v_quote_id;
        DELETE FROM public.quotation_sections WHERE company_id = p_company_id AND quotation_id = v_quote_id;
    END IF;

    v_idx := 0;
    FOR v_section IN SELECT value FROM jsonb_array_elements(p_sections) AS t(value)
    LOOP
        v_idx := v_idx + 1;
        INSERT INTO public.quotation_sections (id, company_id, quotation_id, title, description, sort_order)
        VALUES (
            v_sec_ids[v_idx],
            p_company_id,
            v_quote_id,
            btrim(v_section->>'title'),
            NULLIF(btrim(COALESCE(v_section->>'description', '')), ''),
            v_idx - 1
        );
    END LOOP;

    IF array_length(v_pre_items, 1) IS NOT NULL THEN
        FOR v_idx IN 1 .. array_length(v_pre_items, 1) LOOP
            v_item := v_pre_items[v_idx];
            INSERT INTO public.quotation_items (
                id, company_id, quotation_id, section_id, item_type, material_id, service_id,
                item_code, name, description, hsn_sac_code, unit_name, unit_symbol,
                quantity, unit_price, discount_type, discount_value, tax_treatment, gst_rate,
                line_gross, line_item_discount, line_net_amount, line_quote_discount,
                line_taxable_amount, line_tax_amount, line_total, sort_order
            )
            VALUES (
                (v_item->>'id')::uuid,
                p_company_id,
                v_quote_id,
                NULLIF(v_item->>'section_id', '')::uuid,
                v_item->>'item_type',
                NULLIF(v_item->>'material_id', '')::uuid,
                NULLIF(v_item->>'service_id', '')::uuid,
                NULLIF(v_item->>'item_code', ''),
                v_item->>'name',
                NULLIF(v_item->>'description', ''),
                NULLIF(v_item->>'hsn_sac_code', ''),
                v_item->>'unit_name',
                NULLIF(v_item->>'unit_symbol', ''),
                (v_item->>'quantity')::numeric(12, 3),
                (v_item->>'unit_price')::numeric(14, 2),
                v_item->>'discount_type',
                (v_item->>'discount_value')::numeric(14, 2),
                v_item->>'tax_treatment',
                (v_item->>'gst_rate')::numeric(5, 2),
                (v_item->>'line_gross')::numeric(14, 2),
                (v_item->>'line_item_discount')::numeric(14, 2),
                (v_item->>'line_net_amount')::numeric(14, 2),
                (v_item->>'line_quote_discount')::numeric(14, 2),
                (v_item->>'line_taxable_amount')::numeric(14, 2),
                (v_item->>'line_tax_amount')::numeric(14, 2),
                (v_item->>'line_total')::numeric(14, 2),
                (v_item->>'sort_order')::integer
            );
        END LOOP;
    END IF;

    IF v_clean_notes IS NOT NULL THEN
        INSERT INTO public.quotation_internal_notes (quotation_id, company_id, notes, updated_by)
        VALUES (v_quote_id, p_company_id, v_clean_notes, v_user_id)
        ON CONFLICT (quotation_id) DO UPDATE
        SET notes = EXCLUDED.notes, updated_by = EXCLUDED.updated_by, updated_at = timezone('utc', now());
    ELSE
        DELETE FROM public.quotation_internal_notes WHERE company_id = p_company_id AND quotation_id = v_quote_id;
    END IF;

    RETURN jsonb_build_object(
        'id', v_quote_id,
        'quotation_number', v_quote_number,
        'version', v_new_version
    );
END;
$$;

REVOKE ALL ON FUNCTION public.save_quotation_draft(uuid, uuid, integer, jsonb, jsonb, jsonb, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_quotation_draft(uuid, uuid, integer, jsonb, jsonb, jsonb, text) TO authenticated;

COMMIT;
