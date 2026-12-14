-- Milestone 3.4 — Migration 0008: Quotations, Sections, Line Items, Atomic Numbering & Cost-Isolated Internal Notes
-- Apply order: after 0007_materials_duplicate_protection.sql.
-- Design goals:
--   * Strict company-level multi-tenancy via company_id + composite foreign keys across quotations,
--     customers, sections, items, materials, and services.
--   * Immutable customer, item, rate, and tax snapshots so future catalogue changes never alter historical quotes.
--   * Atomic financial-year / prefix quotation numbering without MAX(number)+1 races.
--   * Optimistic concurrency control (version counter) preventing lost updates.
--   * Confidential internal notes isolated in public.quotation_internal_notes (viewer cannot read/write).
--   * No confidential material/service internal purchase/cost prices stored or exposed in quotations.

BEGIN;

-- =============================================================================
-- 0. Additive Composite Identity Key on public.customers for Same-Company FK Integrity
-- =============================================================================
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'uq_customers_company_id'
          AND conrelid = 'public.customers'::regclass
    ) THEN
        ALTER TABLE public.customers
            ADD CONSTRAINT uq_customers_company_id UNIQUE (company_id, id);
    END IF;
END $$;

-- =============================================================================
-- 1. Company Quotation Numbering Configuration & Atomic Sequences
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_number_configs (
    company_id uuid PRIMARY KEY REFERENCES public.companies(id) ON DELETE CASCADE,
    prefix text NOT NULL DEFAULT 'WQ-' CHECK (char_length(btrim(prefix)) BETWEEN 1 AND 16),
    separator text NOT NULL DEFAULT '-' CHECK (char_length(separator) <= 4),
    use_financial_year boolean NOT NULL DEFAULT true,
    financial_year_format text NOT NULL DEFAULT 'YY-YY' CHECK (financial_year_format IN ('YY-YY', 'YYYY-YY')),
    sequence_padding integer NOT NULL DEFAULT 4 CHECK (sequence_padding BETWEEN 2 AND 8),
    starting_number integer NOT NULL DEFAULT 1 CHECK (starting_number >= 1),
    updated_by uuid REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

DROP TRIGGER IF EXISTS trg_quotation_number_configs_updated_at ON public.quotation_number_configs;
CREATE TRIGGER trg_quotation_number_configs_updated_at
    BEFORE UPDATE ON public.quotation_number_configs
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

CREATE TABLE IF NOT EXISTS public.quotation_number_sequences (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    financial_year_key text NOT NULL CHECK (char_length(btrim(financial_year_key)) BETWEEN 1 AND 16),
    last_number integer NOT NULL DEFAULT 0 CHECK (last_number >= 0),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_quotation_number_sequences_company_fy UNIQUE (company_id, financial_year_key)
);

CREATE INDEX IF NOT EXISTS idx_quotation_number_sequences_company
    ON public.quotation_number_sequences (company_id, financial_year_key);

DROP TRIGGER IF EXISTS trg_quotation_number_sequences_updated_at ON public.quotation_number_sequences;
CREATE TRIGGER trg_quotation_number_sequences_updated_at
    BEFORE UPDATE ON public.quotation_number_sequences
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 2. Quotations Header Table (with Snapshots, Totals & Optimistic Concurrency)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    customer_id uuid NOT NULL,
    quotation_number text NOT NULL CHECK (char_length(btrim(quotation_number)) BETWEEN 1 AND 64),
    financial_year text CHECK (financial_year IS NULL OR char_length(btrim(financial_year)) <= 16),
    sequence_number integer NOT NULL CHECK (sequence_number >= 1),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'sent', 'approved', 'rejected', 'expired', 'archived')),
    version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    revision_number integer NOT NULL DEFAULT 1 CHECK (revision_number >= 1),
    parent_quotation_id uuid REFERENCES public.quotations(id),
    template_id uuid,
    source_type text NOT NULL DEFAULT 'manual' CHECK (source_type IN ('manual', 'ai_assisted', 'template')),
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    project_name text CHECK (project_name IS NULL OR char_length(project_name) <= 200),
    reference_number text CHECK (reference_number IS NULL OR char_length(reference_number) <= 100),
    quotation_date date NOT NULL DEFAULT (timezone('utc', now())::date),
    validity_date date,
    currency_code text NOT NULL DEFAULT 'INR' CHECK (currency_code ~ '^[A-Z]{3}$'),
    -- Historical customer snapshot
    customer_type_snapshot text NOT NULL DEFAULT 'individual' CHECK (customer_type_snapshot IN ('individual', 'business')),
    customer_name_snapshot text NOT NULL CHECK (char_length(btrim(customer_name_snapshot)) BETWEEN 1 AND 200),
    customer_business_name_snapshot text CHECK (customer_business_name_snapshot IS NULL OR char_length(customer_business_name_snapshot) <= 200),
    customer_contact_person_snapshot text CHECK (customer_contact_person_snapshot IS NULL OR char_length(customer_contact_person_snapshot) <= 160),
    customer_email_snapshot text CHECK (customer_email_snapshot IS NULL OR char_length(customer_email_snapshot) <= 255),
    customer_phone_snapshot text CHECK (customer_phone_snapshot IS NULL OR char_length(customer_phone_snapshot) <= 64),
    customer_billing_address_snapshot text CHECK (customer_billing_address_snapshot IS NULL OR char_length(customer_billing_address_snapshot) <= 1000),
    customer_site_address_snapshot text CHECK (customer_site_address_snapshot IS NULL OR char_length(customer_site_address_snapshot) <= 1000),
    customer_city_snapshot text CHECK (customer_city_snapshot IS NULL OR char_length(customer_city_snapshot) <= 100),
    customer_state_snapshot text CHECK (customer_state_snapshot IS NULL OR char_length(customer_state_snapshot) <= 100),
    customer_postal_code_snapshot text CHECK (customer_postal_code_snapshot IS NULL OR char_length(customer_postal_code_snapshot) <= 32),
    customer_country_snapshot text CHECK (customer_country_snapshot IS NULL OR char_length(customer_country_snapshot) <= 100),
    customer_tax_id_snapshot text CHECK (customer_tax_id_snapshot IS NULL OR char_length(customer_tax_id_snapshot) <= 64),
    -- Tax & Place of Supply Configuration
    company_state text CHECK (company_state IS NULL OR char_length(company_state) <= 100),
    place_of_supply_state text CHECK (place_of_supply_state IS NULL OR char_length(place_of_supply_state) <= 100),
    gst_pricing_mode text NOT NULL DEFAULT 'exclusive' CHECK (gst_pricing_mode IN ('exclusive', 'inclusive')),
    tax_mode text NOT NULL DEFAULT 'auto' CHECK (tax_mode IN ('auto', 'cgst_sgst', 'igst')),
    resolved_tax_supply text NOT NULL DEFAULT 'unassigned' CHECK (resolved_tax_supply IN ('cgst_sgst', 'igst', 'unassigned')),
    -- Quotation-Level Discount & Authoritative Financial Totals
    discount_type text NOT NULL DEFAULT 'none' CHECK (discount_type IN ('none', 'percentage', 'fixed')),
    discount_value numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (discount_value >= 0),
    gross_subtotal numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (gross_subtotal >= 0),
    item_discount_total numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (item_discount_total >= 0),
    net_before_quote_discount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (net_before_quote_discount >= 0),
    quote_discount_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (quote_discount_amount >= 0),
    taxable_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (taxable_amount >= 0),
    tax_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (tax_amount >= 0),
    cgst_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (cgst_amount >= 0),
    sgst_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (sgst_amount >= 0),
    igst_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (igst_amount >= 0),
    grand_total numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (grand_total >= 0),
    -- Customer-facing Terms & Notes
    payment_terms text CHECK (payment_terms IS NULL OR char_length(payment_terms) <= 2000),
    terms_and_conditions text CHECK (terms_and_conditions IS NULL OR char_length(terms_and_conditions) <= 5000),
    customer_notes text CHECK (customer_notes IS NULL OR char_length(customer_notes) <= 5000),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    updated_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT chk_quotations_validity_date CHECK (validity_date IS NULL OR validity_date >= quotation_date),
    CONSTRAINT uq_quotations_company_id UNIQUE (company_id, id),
    CONSTRAINT uq_quotations_company_number UNIQUE (company_id, quotation_number),
    CONSTRAINT fk_quotations_company_customer
        FOREIGN KEY (company_id, customer_id)
        REFERENCES public.customers(company_id, id)
);

CREATE INDEX IF NOT EXISTS idx_quotations_company_active_date
    ON public.quotations (company_id, is_active, quotation_date DESC, created_at DESC, id);

CREATE INDEX IF NOT EXISTS idx_quotations_company_customer
    ON public.quotations (company_id, customer_id);

CREATE INDEX IF NOT EXISTS idx_quotations_company_status
    ON public.quotations (company_id, status, is_active);

DROP TRIGGER IF EXISTS trg_quotations_updated_at ON public.quotations;
CREATE TRIGGER trg_quotations_updated_at
    BEFORE UPDATE ON public.quotations
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 3. Protected Internal Quotation Notes (Owner, Admin, Estimator Only; Viewer Excluded)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_internal_notes (
    quotation_id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    notes text CHECK (notes IS NULL OR char_length(notes) <= 5000),
    updated_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT fk_quotation_internal_notes_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_quotation_internal_notes_company
    ON public.quotation_internal_notes (company_id);

DROP TRIGGER IF EXISTS trg_quotation_internal_notes_updated_at ON public.quotation_internal_notes;
CREATE TRIGGER trg_quotation_internal_notes_updated_at
    BEFORE UPDATE ON public.quotation_internal_notes
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 4. Quotation Sections (Optional Ordered Grouping)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_sections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 160),
    description text CHECK (description IS NULL OR char_length(description) <= 1000),
    sort_order integer NOT NULL CHECK (sort_order >= 0),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_quotation_sections_company_id UNIQUE (company_id, id),
    CONSTRAINT uq_quotation_sections_company_quote_id UNIQUE (company_id, quotation_id, id),
    CONSTRAINT fk_quotation_sections_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_quotation_sections_quote_order
    ON public.quotation_sections (company_id, quotation_id, sort_order, id);

DROP TRIGGER IF EXISTS trg_quotation_sections_updated_at ON public.quotation_sections;
CREATE TRIGGER trg_quotation_sections_updated_at
    BEFORE UPDATE ON public.quotation_sections
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 5. Quotation Line Items (Material, Service, or Custom Snapshots)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    section_id uuid,
    item_type text NOT NULL CHECK (item_type IN ('material', 'service', 'custom')),
    material_id uuid,
    service_id uuid,
    item_code text CHECK (item_code IS NULL OR char_length(item_code) <= 64),
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 200),
    description text CHECK (description IS NULL OR char_length(description) <= 2000),
    hsn_sac_code text CHECK (hsn_sac_code IS NULL OR char_length(hsn_sac_code) <= 20),
    unit_name text NOT NULL DEFAULT 'Nos' CHECK (char_length(btrim(unit_name)) BETWEEN 1 AND 60),
    unit_symbol text CHECK (unit_symbol IS NULL OR char_length(unit_symbol) <= 20),
    quantity numeric(12, 3) NOT NULL CHECK (quantity > 0),
    unit_price numeric(14, 2) NOT NULL CHECK (unit_price >= 0),
    discount_type text NOT NULL DEFAULT 'none' CHECK (discount_type IN ('none', 'percentage', 'fixed')),
    discount_value numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (discount_value >= 0),
    tax_treatment text NOT NULL DEFAULT 'taxable' CHECK (tax_treatment IN ('taxable', 'zero_rated', 'exempt')),
    gst_rate numeric(5, 2) NOT NULL DEFAULT 0.00 CHECK (gst_rate >= 0 AND gst_rate <= 100),
    line_gross numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_gross >= 0),
    line_item_discount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_item_discount >= 0),
    line_net_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_net_amount >= 0),
    line_quote_discount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_quote_discount >= 0),
    line_taxable_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_taxable_amount >= 0),
    line_tax_amount numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_tax_amount >= 0),
    line_total numeric(14, 2) NOT NULL DEFAULT 0.00 CHECK (line_total >= 0),
    sort_order integer NOT NULL CHECK (sort_order >= 0),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT chk_quotation_items_source_match CHECK (
        (item_type = 'material' AND service_id IS NULL)
        OR (item_type = 'service' AND material_id IS NULL)
        OR (item_type = 'custom' AND material_id IS NULL AND service_id IS NULL)
    ),
    CONSTRAINT chk_quotation_items_tax_treatment CHECK (
        tax_treatment = 'taxable' OR gst_rate = 0
    ),
    CONSTRAINT fk_quotation_items_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id) ON DELETE CASCADE,
    CONSTRAINT fk_quotation_items_company_section
        FOREIGN KEY (company_id, quotation_id, section_id)
        REFERENCES public.quotation_sections(company_id, quotation_id, id),
    CONSTRAINT fk_quotation_items_company_material
        FOREIGN KEY (company_id, material_id)
        REFERENCES public.materials(company_id, id),
    CONSTRAINT fk_quotation_items_company_service
        FOREIGN KEY (company_id, service_id)
        REFERENCES public.services(company_id, id)
);

CREATE INDEX IF NOT EXISTS idx_quotation_items_quote_order
    ON public.quotation_items (company_id, quotation_id, sort_order, id);

CREATE INDEX IF NOT EXISTS idx_quotation_items_section
    ON public.quotation_items (company_id, section_id);

DROP TRIGGER IF EXISTS trg_quotation_items_updated_at ON public.quotation_items;
CREATE TRIGGER trg_quotation_items_updated_at
    BEFORE UPDATE ON public.quotation_items
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 6. Explicit Table Grants (No Direct DELETE Grants to Authenticated Roles)
-- =============================================================================
REVOKE ALL ON TABLE
    public.quotation_number_configs,
    public.quotation_number_sequences,
    public.quotations,
    public.quotation_internal_notes,
    public.quotation_sections,
    public.quotation_items
FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.quotation_number_configs,
    public.quotations,
    public.quotation_internal_notes,
    public.quotation_sections,
    public.quotation_items
TO authenticated;

GRANT SELECT ON TABLE public.quotation_number_sequences TO authenticated;

GRANT ALL ON TABLE
    public.quotation_number_configs,
    public.quotation_number_sequences,
    public.quotations,
    public.quotation_internal_notes,
    public.quotation_sections,
    public.quotation_items
TO service_role;

-- =============================================================================
-- 7. Role Helper & Immutable / Archive Guard Triggers
-- =============================================================================
CREATE OR REPLACE FUNCTION public.can_edit_company_quotations(target_company_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.company_members cm
        WHERE cm.company_id = target_company_id
          AND cm.user_id = (SELECT auth.uid())
          AND cm.is_active = true
          AND cm.role IN ('owner', 'admin', 'estimator')
    );
$$;

REVOKE ALL ON FUNCTION public.can_edit_company_quotations(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.can_edit_company_quotations(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.guard_quotation_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'Quotation ID is immutable.' USING ERRCODE = '42501';
    END IF;
    IF NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'Quotation company_id cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF NEW.quotation_number IS DISTINCT FROM OLD.quotation_number THEN
        RAISE EXCEPTION 'Quotation number is immutable once assigned.' USING ERRCODE = '42501';
    END IF;
    IF NEW.financial_year IS DISTINCT FROM OLD.financial_year THEN
        RAISE EXCEPTION 'Quotation financial_year is immutable once assigned.' USING ERRCODE = '42501';
    END IF;
    IF NEW.sequence_number IS DISTINCT FROM OLD.sequence_number THEN
        RAISE EXCEPTION 'Quotation sequence_number is immutable once assigned.' USING ERRCODE = '42501';
    END IF;
    IF NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'Quotation created_by cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Quotation created_at cannot be changed.' USING ERRCODE = '42501';
    END IF;
    IF NEW.is_active IS DISTINCT FROM OLD.is_active
       AND NOT public.is_company_admin(OLD.company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may archive or restore quotations.'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_quotation_changes() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_quotation_changes ON public.quotations;
CREATE TRIGGER trg_guard_quotation_changes
    BEFORE UPDATE ON public.quotations
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_quotation_changes();

-- =============================================================================
-- 8. Row Level Security Policies
-- =============================================================================
ALTER TABLE public.quotation_number_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotation_number_sequences ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotation_internal_notes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotation_sections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.quotation_items ENABLE ROW LEVEL SECURITY;

-- quotation_number_configs: members view; only owners/admins configure
DROP POLICY IF EXISTS quotation_number_configs_select_member ON public.quotation_number_configs;
CREATE POLICY quotation_number_configs_select_member
    ON public.quotation_number_configs FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS quotation_number_configs_insert_admin ON public.quotation_number_configs;
CREATE POLICY quotation_number_configs_insert_admin
    ON public.quotation_number_configs FOR INSERT TO authenticated
    WITH CHECK (public.is_company_admin(company_id));

DROP POLICY IF EXISTS quotation_number_configs_update_admin ON public.quotation_number_configs;
CREATE POLICY quotation_number_configs_update_admin
    ON public.quotation_number_configs FOR UPDATE TO authenticated
    USING (public.is_company_admin(company_id))
    WITH CHECK (public.is_company_admin(company_id));

-- quotation_number_sequences: members view only; mutations happen atomically inside SECURITY DEFINER RPC
DROP POLICY IF EXISTS quotation_number_sequences_select_member ON public.quotation_number_sequences;
CREATE POLICY quotation_number_sequences_select_member
    ON public.quotation_number_sequences FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

-- quotations
DROP POLICY IF EXISTS quotations_select_member ON public.quotations;
CREATE POLICY quotations_select_member
    ON public.quotations FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS quotations_insert_editor ON public.quotations;
CREATE POLICY quotations_insert_editor
    ON public.quotations FOR INSERT TO authenticated
    WITH CHECK (
        public.can_edit_company_quotations(company_id)
        AND created_by = (SELECT auth.uid())
        AND updated_by = (SELECT auth.uid())
        AND (is_active = true OR public.is_company_admin(company_id))
    );

DROP POLICY IF EXISTS quotations_update_editor ON public.quotations;
CREATE POLICY quotations_update_editor
    ON public.quotations FOR UPDATE TO authenticated
    USING (public.can_edit_company_quotations(company_id))
    WITH CHECK (public.can_edit_company_quotations(company_id));

-- quotation_internal_notes (restricted from viewer)
DROP POLICY IF EXISTS quotation_internal_notes_select_editor ON public.quotation_internal_notes;
CREATE POLICY quotation_internal_notes_select_editor
    ON public.quotation_internal_notes FOR SELECT TO authenticated
    USING (public.can_edit_company_quotations(company_id));

DROP POLICY IF EXISTS quotation_internal_notes_insert_editor ON public.quotation_internal_notes;
CREATE POLICY quotation_internal_notes_insert_editor
    ON public.quotation_internal_notes FOR INSERT TO authenticated
    WITH CHECK (
        public.can_edit_company_quotations(company_id)
        AND updated_by = (SELECT auth.uid())
    );

DROP POLICY IF EXISTS quotation_internal_notes_update_editor ON public.quotation_internal_notes;
CREATE POLICY quotation_internal_notes_update_editor
    ON public.quotation_internal_notes FOR UPDATE TO authenticated
    USING (public.can_edit_company_quotations(company_id))
    WITH CHECK (public.can_edit_company_quotations(company_id));

-- quotation_sections
DROP POLICY IF EXISTS quotation_sections_select_member ON public.quotation_sections;
CREATE POLICY quotation_sections_select_member
    ON public.quotation_sections FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS quotation_sections_insert_editor ON public.quotation_sections;
CREATE POLICY quotation_sections_insert_editor
    ON public.quotation_sections FOR INSERT TO authenticated
    WITH CHECK (public.can_edit_company_quotations(company_id));

DROP POLICY IF EXISTS quotation_sections_update_editor ON public.quotation_sections;
CREATE POLICY quotation_sections_update_editor
    ON public.quotation_sections FOR UPDATE TO authenticated
    USING (public.can_edit_company_quotations(company_id))
    WITH CHECK (public.can_edit_company_quotations(company_id));

-- quotation_items
DROP POLICY IF EXISTS quotation_items_select_member ON public.quotation_items;
CREATE POLICY quotation_items_select_member
    ON public.quotation_items FOR SELECT TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS quotation_items_insert_editor ON public.quotation_items;
CREATE POLICY quotation_items_insert_editor
    ON public.quotation_items FOR INSERT TO authenticated
    WITH CHECK (public.can_edit_company_quotations(company_id));

DROP POLICY IF EXISTS quotation_items_update_editor ON public.quotation_items;
CREATE POLICY quotation_items_update_editor
    ON public.quotation_items FOR UPDATE TO authenticated
    USING (public.can_edit_company_quotations(company_id))
    WITH CHECK (public.can_edit_company_quotations(company_id));

-- =============================================================================
-- 9. Transactional Save & Atomic Numbering RPCs (SECURITY DEFINER, search_path='')
-- =============================================================================
CREATE OR REPLACE FUNCTION public.compute_quotation_financial_year(
    p_quote_date date,
    p_format text DEFAULT 'YY-YY'
)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
SET search_path = ''
AS $$
DECLARE
    v_year integer := EXTRACT(YEAR FROM p_quote_date)::integer;
    v_month integer := EXTRACT(MONTH FROM p_quote_date)::integer;
    v_start_year integer;
    v_end_year integer;
BEGIN
    -- Indian financial year runs April 1 through March 31
    IF v_month >= 4 THEN
        v_start_year := v_year;
    ELSE
        v_start_year := v_year - 1;
    END IF;
    v_end_year := v_start_year + 1;

    IF p_format = 'YYYY-YY' THEN
        RETURN v_start_year::text || '-' || lpad((v_end_year % 100)::text, 2, '0');
    END IF;
    RETURN lpad((v_start_year % 100)::text, 2, '0') || '-' || lpad((v_end_year % 100)::text, 2, '0');
END;
$$;

REVOKE ALL ON FUNCTION public.compute_quotation_financial_year(date, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.compute_quotation_financial_year(date, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.format_quotation_number(
    p_prefix text,
    p_separator text,
    p_financial_year text,
    p_use_financial_year boolean,
    p_padding integer,
    p_sequence_number integer
)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
SET search_path = ''
AS $$
DECLARE
    v_prefix text := btrim(COALESCE(p_prefix, 'WQ-'));
    v_sep text := COALESCE(p_separator, '-');
    v_padded text := lpad(p_sequence_number::text, GREATEST(2, LEAST(8, COALESCE(p_padding, 4))), '0');
    v_joiner text;
BEGIN
    IF v_prefix = '' THEN
        v_prefix := 'WQ-';
    END IF;

    v_joiner := CASE
        WHEN v_sep <> '' THEN v_sep
        WHEN right(v_prefix, 1) IN ('-', '/', '_') THEN ''
        ELSE '-'
    END;

    IF right(v_prefix, 1) IN ('-', '/', '_') AND v_sep <> '' AND right(v_prefix, 1) = left(v_sep, 1) THEN
        -- Avoid doubled delimiters such as WQ--26-27-0001
        v_joiner := substr(v_sep, 2);
    END IF;

    IF COALESCE(p_use_financial_year, true) AND NULLIF(btrim(COALESCE(p_financial_year, '')), '') IS NOT NULL THEN
        RETURN v_prefix || v_joiner || btrim(p_financial_year) || COALESCE(NULLIF(v_sep, ''), '-') || v_padded;
    END IF;

    RETURN v_prefix || v_joiner || v_padded;
END;
$$;

REVOKE ALL ON FUNCTION public.format_quotation_number(text, text, text, boolean, integer, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.format_quotation_number(text, text, text, boolean, integer, integer) TO authenticated;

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
    v_cfg public.quotation_number_configs;
    v_company_prefix text;
    v_quote_date date;
    v_fy_key text;
    v_fy_label text;
    v_seq_num integer;
    v_quote_number text;
    v_new_version integer;
    v_section jsonb;
    v_item jsonb;
    v_sec_id uuid;
    v_customer_id uuid;
    v_clean_notes text := NULLIF(btrim(COALESCE(p_internal_notes, '')), '');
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

    v_customer_id := (p_header->>'customer_id')::uuid;
    IF NOT EXISTS (
        SELECT 1
        FROM public.customers c
        WHERE c.id = v_customer_id
          AND c.company_id = p_company_id
    ) THEN
        RAISE EXCEPTION 'Selected customer does not belong to the active company.'
            USING ERRCODE = '23503';
    END IF;

    v_quote_date := COALESCE((p_header->>'quotation_date')::date, timezone('utc', now())::date);

    IF p_quotation_id IS NULL THEN
        -- Serialize atomic numbering initialization/allocation cleanly per company & FY
        SELECT c.quote_prefix INTO v_company_prefix
        FROM public.companies c
        WHERE c.id = p_company_id;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'Company not found.' USING ERRCODE = 'P0002';
        END IF;

        INSERT INTO public.quotation_number_configs (
            company_id,
            prefix,
            separator,
            use_financial_year,
            financial_year_format,
            sequence_padding,
            starting_number,
            updated_by
        )
        VALUES (
            p_company_id,
            COALESCE(NULLIF(btrim(v_company_prefix), ''), 'WQ-'),
            '-',
            true,
            'YY-YY',
            4,
            1,
            v_user_id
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

        -- Atomic sequence allocation without MAX(number)+1
        INSERT INTO public.quotation_number_sequences (company_id, financial_year_key, last_number)
        VALUES (p_company_id, v_fy_key, v_cfg.starting_number)
        ON CONFLICT (company_id, financial_year_key) DO UPDATE
        SET last_number = GREATEST(public.quotation_number_sequences.last_number + 1, v_cfg.starting_number),
            updated_at = timezone('utc', now())
        RETURNING last_number INTO v_seq_num;

        v_quote_number := public.format_quotation_number(
            v_cfg.prefix,
            v_cfg.separator,
            v_fy_label,
            v_cfg.use_financial_year,
            v_cfg.sequence_padding,
            v_seq_num
        );

        v_new_version := 1;

        INSERT INTO public.quotations (
            company_id,
            customer_id,
            quotation_number,
            financial_year,
            sequence_number,
            status,
            version,
            source_type,
            title,
            project_name,
            reference_number,
            quotation_date,
            validity_date,
            currency_code,
            customer_type_snapshot,
            customer_name_snapshot,
            customer_business_name_snapshot,
            customer_contact_person_snapshot,
            customer_email_snapshot,
            customer_phone_snapshot,
            customer_billing_address_snapshot,
            customer_site_address_snapshot,
            customer_city_snapshot,
            customer_state_snapshot,
            customer_postal_code_snapshot,
            customer_country_snapshot,
            customer_tax_id_snapshot,
            company_state,
            place_of_supply_state,
            gst_pricing_mode,
            tax_mode,
            resolved_tax_supply,
            discount_type,
            discount_value,
            gross_subtotal,
            item_discount_total,
            net_before_quote_discount,
            quote_discount_amount,
            taxable_amount,
            tax_amount,
            cgst_amount,
            sgst_amount,
            igst_amount,
            grand_total,
            payment_terms,
            terms_and_conditions,
            customer_notes,
            created_by,
            updated_by
        )
        VALUES (
            p_company_id,
            v_customer_id,
            v_quote_number,
            v_fy_label,
            v_seq_num,
            'draft',
            1,
            COALESCE(NULLIF(p_header->>'source_type', ''), 'manual'),
            btrim(p_header->>'title'),
            NULLIF(btrim(COALESCE(p_header->>'project_name', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'reference_number', '')), ''),
            v_quote_date,
            NULLIF(p_header->>'validity_date', '')::date,
            UPPER(COALESCE(NULLIF(p_header->>'currency_code', ''), 'INR')),
            COALESCE(NULLIF(p_header->>'customer_type_snapshot', ''), 'individual'),
            btrim(p_header->>'customer_name_snapshot'),
            NULLIF(btrim(COALESCE(p_header->>'customer_business_name_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_contact_person_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_email_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_phone_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_billing_address_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_site_address_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_city_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_state_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_postal_code_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_country_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_tax_id_snapshot', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'company_state', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'place_of_supply_state', '')), ''),
            COALESCE(NULLIF(p_header->>'gst_pricing_mode', ''), 'exclusive'),
            COALESCE(NULLIF(p_header->>'tax_mode', ''), 'auto'),
            COALESCE(NULLIF(p_header->>'resolved_tax_supply', ''), 'unassigned'),
            COALESCE(NULLIF(p_header->>'discount_type', ''), 'none'),
            COALESCE((p_header->>'discount_value')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'gross_subtotal')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'item_discount_total')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'net_before_quote_discount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'quote_discount_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'taxable_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'tax_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'cgst_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'sgst_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'igst_amount')::numeric(14, 2), 0.00),
            COALESCE((p_header->>'grand_total')::numeric(14, 2), 0.00),
            NULLIF(btrim(COALESCE(p_header->>'payment_terms', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'terms_and_conditions', '')), ''),
            NULLIF(btrim(COALESCE(p_header->>'customer_notes', '')), ''),
            v_user_id,
            v_user_id
        )
        RETURNING id INTO v_quote_id;
    ELSE
        -- Lock quotation row & enforce optimistic concurrency
        SELECT * INTO v_existing
        FROM public.quotations q
        WHERE q.id = p_quotation_id
          AND q.company_id = p_company_id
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
            RAISE EXCEPTION 'Only active draft quotations can be modified.'
                USING ERRCODE = '42501';
        END IF;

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
            validity_date = NULLIF(p_header->>'validity_date', '')::date,
            currency_code = UPPER(COALESCE(NULLIF(p_header->>'currency_code', ''), 'INR')),
            customer_type_snapshot = COALESCE(NULLIF(p_header->>'customer_type_snapshot', ''), 'individual'),
            customer_name_snapshot = btrim(p_header->>'customer_name_snapshot'),
            customer_business_name_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_business_name_snapshot', '')), ''),
            customer_contact_person_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_contact_person_snapshot', '')), ''),
            customer_email_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_email_snapshot', '')), ''),
            customer_phone_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_phone_snapshot', '')), ''),
            customer_billing_address_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_billing_address_snapshot', '')), ''),
            customer_site_address_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_site_address_snapshot', '')), ''),
            customer_city_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_city_snapshot', '')), ''),
            customer_state_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_state_snapshot', '')), ''),
            customer_postal_code_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_postal_code_snapshot', '')), ''),
            customer_country_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_country_snapshot', '')), ''),
            customer_tax_id_snapshot = NULLIF(btrim(COALESCE(p_header->>'customer_tax_id_snapshot', '')), ''),
            company_state = NULLIF(btrim(COALESCE(p_header->>'company_state', '')), ''),
            place_of_supply_state = NULLIF(btrim(COALESCE(p_header->>'place_of_supply_state', '')), ''),
            gst_pricing_mode = COALESCE(NULLIF(p_header->>'gst_pricing_mode', ''), 'exclusive'),
            tax_mode = COALESCE(NULLIF(p_header->>'tax_mode', ''), 'auto'),
            resolved_tax_supply = COALESCE(NULLIF(p_header->>'resolved_tax_supply', ''), 'unassigned'),
            discount_type = COALESCE(NULLIF(p_header->>'discount_type', ''), 'none'),
            discount_value = COALESCE((p_header->>'discount_value')::numeric(14, 2), 0.00),
            gross_subtotal = COALESCE((p_header->>'gross_subtotal')::numeric(14, 2), 0.00),
            item_discount_total = COALESCE((p_header->>'item_discount_total')::numeric(14, 2), 0.00),
            net_before_quote_discount = COALESCE((p_header->>'net_before_quote_discount')::numeric(14, 2), 0.00),
            quote_discount_amount = COALESCE((p_header->>'quote_discount_amount')::numeric(14, 2), 0.00),
            taxable_amount = COALESCE((p_header->>'taxable_amount')::numeric(14, 2), 0.00),
            tax_amount = COALESCE((p_header->>'tax_amount')::numeric(14, 2), 0.00),
            cgst_amount = COALESCE((p_header->>'cgst_amount')::numeric(14, 2), 0.00),
            sgst_amount = COALESCE((p_header->>'sgst_amount')::numeric(14, 2), 0.00),
            igst_amount = COALESCE((p_header->>'igst_amount')::numeric(14, 2), 0.00),
            grand_total = COALESCE((p_header->>'grand_total')::numeric(14, 2), 0.00),
            payment_terms = NULLIF(btrim(COALESCE(p_header->>'payment_terms', '')), ''),
            terms_and_conditions = NULLIF(btrim(COALESCE(p_header->>'terms_and_conditions', '')), ''),
            customer_notes = NULLIF(btrim(COALESCE(p_header->>'customer_notes', '')), ''),
            updated_by = v_user_id
        WHERE id = v_quote_id
          AND company_id = p_company_id;

        -- Replace child lines transactionally inside the same save
        DELETE FROM public.quotation_items
        WHERE company_id = p_company_id
          AND quotation_id = v_quote_id;

        DELETE FROM public.quotation_sections
        WHERE company_id = p_company_id
          AND quotation_id = v_quote_id;
    END IF;

    -- Insert sections
    FOR v_section IN SELECT value FROM jsonb_array_elements(p_sections) AS t(value)
    LOOP
        v_sec_id := COALESCE(NULLIF(v_section->>'id', '')::uuid, gen_random_uuid());
        INSERT INTO public.quotation_sections (
            id,
            company_id,
            quotation_id,
            title,
            description,
            sort_order
        )
        VALUES (
            v_sec_id,
            p_company_id,
            v_quote_id,
            btrim(v_section->>'title'),
            NULLIF(btrim(COALESCE(v_section->>'description', '')), ''),
            COALESCE((v_section->>'sort_order')::integer, 0)
        );
    END LOOP;

    -- Insert items (composite FKs guarantee same-company section, material, and service)
    FOR v_item IN SELECT value FROM jsonb_array_elements(p_items) AS t(value)
    LOOP
        INSERT INTO public.quotation_items (
            id,
            company_id,
            quotation_id,
            section_id,
            item_type,
            material_id,
            service_id,
            item_code,
            name,
            description,
            hsn_sac_code,
            unit_name,
            unit_symbol,
            quantity,
            unit_price,
            discount_type,
            discount_value,
            tax_treatment,
            gst_rate,
            line_gross,
            line_item_discount,
            line_net_amount,
            line_quote_discount,
            line_taxable_amount,
            line_tax_amount,
            line_total,
            sort_order
        )
        VALUES (
            COALESCE(NULLIF(v_item->>'id', '')::uuid, gen_random_uuid()),
            p_company_id,
            v_quote_id,
            NULLIF(v_item->>'section_id', '')::uuid,
            COALESCE(NULLIF(v_item->>'item_type', ''), 'custom'),
            NULLIF(v_item->>'material_id', '')::uuid,
            NULLIF(v_item->>'service_id', '')::uuid,
            NULLIF(btrim(COALESCE(v_item->>'item_code', '')), ''),
            btrim(v_item->>'name'),
            NULLIF(btrim(COALESCE(v_item->>'description', '')), ''),
            NULLIF(btrim(COALESCE(v_item->>'hsn_sac_code', '')), ''),
            COALESCE(NULLIF(btrim(COALESCE(v_item->>'unit_name', '')), ''), 'Nos'),
            NULLIF(btrim(COALESCE(v_item->>'unit_symbol', '')), ''),
            (v_item->>'quantity')::numeric(12, 3),
            (v_item->>'unit_price')::numeric(14, 2),
            COALESCE(NULLIF(v_item->>'discount_type', ''), 'none'),
            COALESCE((v_item->>'discount_value')::numeric(14, 2), 0.00),
            COALESCE(NULLIF(v_item->>'tax_treatment', ''), 'taxable'),
            COALESCE((v_item->>'gst_rate')::numeric(5, 2), 0.00),
            COALESCE((v_item->>'line_gross')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_item_discount')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_net_amount')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_quote_discount')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_taxable_amount')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_tax_amount')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'line_total')::numeric(14, 2), 0.00),
            COALESCE((v_item->>'sort_order')::integer, 0)
        );
    END LOOP;

    IF v_clean_notes IS NOT NULL THEN
        INSERT INTO public.quotation_internal_notes (
            quotation_id,
            company_id,
            notes,
            updated_by
        )
        VALUES (
            v_quote_id,
            p_company_id,
            v_clean_notes,
            v_user_id
        )
        ON CONFLICT (quotation_id) DO UPDATE
        SET notes = EXCLUDED.notes,
            updated_by = EXCLUDED.updated_by,
            updated_at = timezone('utc', now());
    ELSE
        DELETE FROM public.quotation_internal_notes
        WHERE company_id = p_company_id
          AND quotation_id = v_quote_id;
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
