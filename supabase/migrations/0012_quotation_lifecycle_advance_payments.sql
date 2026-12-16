-- WireQuote Phase 3, Milestone 3.6 — Migration 0012:
-- Quotation Lifecycle State Machine, Revision Families, Duplication,
-- Requested Advance Configuration, Payment & Reversal Ledger, Activity History,
-- and Tenant-Scoped Dashboard Aggregation.
-- Apply order: after 0011_quotation_template_concurrency_guard.sql.
-- Does NOT modify previously applied migrations 0001-0011.

BEGIN;

-- =============================================================================
-- 1. Company Business Timezone Policy (Used for Consistent Validity Date Expiry)
-- =============================================================================
ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS timezone text NOT NULL DEFAULT 'Asia/Kolkata';

CREATE OR REPLACE FUNCTION public.guard_company_timezone()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    NEW.timezone := COALESCE(NULLIF(btrim(NEW.timezone), ''), 'Asia/Kolkata');
    IF NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_timezone_names tz
        WHERE tz.name = NEW.timezone
    ) THEN
        RAISE EXCEPTION 'Invalid IANA timezone: %.', NEW.timezone USING ERRCODE = '22023';
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_company_timezone() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_company_timezone ON public.companies;
CREATE TRIGGER trg_guard_company_timezone
    BEFORE INSERT OR UPDATE OF timezone ON public.companies
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_company_timezone();

CREATE OR REPLACE FUNCTION public.get_company_business_date(p_company_id uuid)
RETURNS date
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT (
        timezone(
            COALESCE(
                (SELECT c.timezone FROM public.companies c WHERE c.id = p_company_id),
                'Asia/Kolkata'
            ),
            timezone('utc', now())
        )
    )::date;
$$;

REVOKE ALL ON FUNCTION public.get_company_business_date(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_company_business_date(uuid) TO authenticated;

-- =============================================================================
-- 2. Extend public.quotations for Lifecycle, Revisions, Advance & Payment Totals
-- =============================================================================
DO $$
DECLARE
    v_conname text;
BEGIN
    FOR v_conname IN
        SELECT c.conname
        FROM pg_constraint c
        WHERE c.conrelid = 'public.quotations'::regclass
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) ILIKE '%status IN%'
    LOOP
        EXECUTE format('ALTER TABLE public.quotations DROP CONSTRAINT IF EXISTS %I', v_conname);
    END LOOP;
END $$;

-- Normalize legacy statuses accurately without fabricating acceptance or expiry history
UPDATE public.quotations
SET status = CASE
        WHEN status = 'approved' THEN 'accepted'
        WHEN status = 'archived' THEN 'draft'
        ELSE status
    END,
    is_active = CASE
        WHEN status = 'archived' THEN false
        ELSE is_active
    END
WHERE status IN ('approved', 'archived');

ALTER TABLE public.quotations
    ADD COLUMN IF NOT EXISTS root_quotation_id uuid,
    ADD COLUMN IF NOT EXISTS is_latest_revision boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS superseded_by_quotation_id uuid,
    ADD COLUMN IF NOT EXISTS requested_advance_type text NOT NULL DEFAULT 'none',
    ADD COLUMN IF NOT EXISTS requested_advance_value numeric(14, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS requested_advance_amount numeric(14, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS total_received numeric(14, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS outstanding_balance numeric(14, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS is_finalized boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS finalized_at timestamptz,
    ADD COLUMN IF NOT EXISTS finalized_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS sent_at timestamptz,
    ADD COLUMN IF NOT EXISTS sent_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS accepted_at timestamptz,
    ADD COLUMN IF NOT EXISTS accepted_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS rejected_at timestamptz,
    ADD COLUMN IF NOT EXISTS rejected_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS expired_at timestamptz,
    ADD COLUMN IF NOT EXISTS expired_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS superseded_at timestamptz,
    ADD COLUMN IF NOT EXISTS superseded_by uuid REFERENCES auth.users(id),
    ADD COLUMN IF NOT EXISTS lifecycle_reason text;

UPDATE public.quotations
SET root_quotation_id = COALESCE(parent_quotation_id, id),
    outstanding_balance = grand_total - COALESCE(total_received, 0.00)
WHERE root_quotation_id IS NULL
   OR outstanding_balance <> grand_total - COALESCE(total_received, 0.00);

ALTER TABLE public.quotations
    ALTER COLUMN root_quotation_id SET NOT NULL;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_status' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_status
            CHECK (status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'superseded'));
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_requested_advance_type' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_requested_advance_type
            CHECK (requested_advance_type IN ('none', 'fixed', 'percentage'));
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_requested_advance_math' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_requested_advance_math
            CHECK (
                requested_advance_value >= 0
                AND requested_advance_amount >= 0
                AND requested_advance_amount <= grand_total
                AND (
                    (requested_advance_type = 'none' AND requested_advance_value = 0 AND requested_advance_amount = 0)
                    OR (requested_advance_type = 'fixed' AND requested_advance_value <= grand_total AND requested_advance_amount = requested_advance_value)
                    OR (requested_advance_type = 'percentage' AND requested_advance_value <= 100.00 AND requested_advance_amount = round((grand_total * requested_advance_value) / 100.0, 2))
                )
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_payment_balance_math' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_payment_balance_math
            CHECK (
                total_received >= 0
                AND total_received <= grand_total
                AND outstanding_balance >= 0
                AND outstanding_balance = grand_total - total_received
            );
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_quotations_lifecycle_reason_len' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_lifecycle_reason_len
            CHECK (lifecycle_reason IS NULL OR char_length(lifecycle_reason) <= 500);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_quotations_company_root_revision' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT uq_quotations_company_root_revision
            UNIQUE (company_id, root_quotation_id, revision_number);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_quotations_company_root' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT fk_quotations_company_root
            FOREIGN KEY (company_id, root_quotation_id)
            REFERENCES public.quotations(company_id, id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_quotations_company_superseded_by' AND conrelid = 'public.quotations'::regclass
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT fk_quotations_company_superseded_by
            FOREIGN KEY (company_id, superseded_by_quotation_id)
            REFERENCES public.quotations(company_id, id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_quotations_company_root_rev
    ON public.quotations (company_id, root_quotation_id, revision_number DESC);

CREATE INDEX IF NOT EXISTS idx_quotations_company_latest
    ON public.quotations (company_id, is_latest_revision, is_active, status);

CREATE UNIQUE INDEX IF NOT EXISTS uq_quotations_one_latest_revision
    ON public.quotations (company_id, root_quotation_id)
    WHERE is_latest_revision = true;

-- =============================================================================
-- 3. Quotation Payment & Reversal Ledger (Append-Only; No Direct Client Writes)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_payments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    entry_type text NOT NULL CHECK (entry_type IN ('payment', 'reversal')),
    reversed_payment_id uuid,
    amount numeric(14, 2) NOT NULL CHECK (amount > 0),
    payment_date date NOT NULL,
    payment_category text NOT NULL DEFAULT 'advance' CHECK (payment_category IN ('advance', 'milestone', 'balance', 'final', 'other')),
    payment_method text NOT NULL CHECK (payment_method IN ('bank_transfer', 'upi', 'cheque', 'cash', 'card', 'other')),
    reference_number text CHECK (reference_number IS NULL OR char_length(reference_number) <= 120),
    idempotency_key text NOT NULL CHECK (char_length(btrim(idempotency_key)) BETWEEN 1 AND 128),
    recorded_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT uq_quotation_payments_company_id UNIQUE (company_id, id),
    CONSTRAINT uq_quotation_payments_idempotency UNIQUE (company_id, quotation_id, idempotency_key),
    CONSTRAINT chk_quotation_payments_reversal_link CHECK (
        (entry_type = 'payment' AND reversed_payment_id IS NULL)
        OR (entry_type = 'reversal' AND reversed_payment_id IS NOT NULL)
    ),
    CONSTRAINT fk_quotation_payments_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id),
    CONSTRAINT fk_quotation_payments_company_reversed
        FOREIGN KEY (company_id, reversed_payment_id)
        REFERENCES public.quotation_payments(company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_quotation_payments_single_reversal
    ON public.quotation_payments (company_id, reversed_payment_id)
    WHERE reversed_payment_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_quotation_payments_company_quote
    ON public.quotation_payments (company_id, quotation_id, payment_date DESC, created_at DESC);

ALTER TABLE public.quotation_payments ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_payments FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_payments TO authenticated;
GRANT ALL ON TABLE public.quotation_payments TO service_role;

DROP POLICY IF EXISTS quotation_payments_select_member ON public.quotation_payments;
CREATE POLICY quotation_payments_select_member
    ON public.quotation_payments
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

-- Confidential Payment & Reversal Notes (Owner, Admin, Estimator Only; Viewer Excluded at DB Level)
CREATE TABLE IF NOT EXISTS public.quotation_payment_notes (
    payment_id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    notes text CHECK (notes IS NULL OR char_length(notes) <= 1000),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT fk_quotation_payment_notes_company_payment
        FOREIGN KEY (company_id, payment_id)
        REFERENCES public.quotation_payments(company_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_quotation_payment_notes_company
    ON public.quotation_payment_notes (company_id);

ALTER TABLE public.quotation_payment_notes ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_payment_notes FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_payment_notes TO authenticated;
GRANT ALL ON TABLE public.quotation_payment_notes TO service_role;

DROP POLICY IF EXISTS quotation_payment_notes_select_editor ON public.quotation_payment_notes;
CREATE POLICY quotation_payment_notes_select_editor
    ON public.quotation_payment_notes
    FOR SELECT
    TO authenticated
    USING (public.can_edit_company_quotations(company_id));

-- =============================================================================
-- 4. Append-Only Quotation Activity History (No Direct Client Writes)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.quotation_activity_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    quotation_id uuid NOT NULL,
    event_type text NOT NULL CHECK (
        event_type IN (
            'quotation_created',
            'draft_updated',
            'template_assigned',
            'quotation_finalized',
            'quotation_sent',
            'quotation_accepted',
            'quotation_rejected',
            'quotation_expired',
            'quotation_superseded',
            'revision_created',
            'quotation_duplicated',
            'payment_recorded',
            'payment_reversed',
            'quotation_archived',
            'quotation_restored'
        )
    ),
    actor_user_id uuid NOT NULL REFERENCES auth.users(id),
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT fk_quotation_activity_company_quotation
        FOREIGN KEY (company_id, quotation_id)
        REFERENCES public.quotations(company_id, id)
);

CREATE INDEX IF NOT EXISTS idx_quotation_activity_company_quote_time
    ON public.quotation_activity_events (company_id, quotation_id, created_at DESC, id);

CREATE INDEX IF NOT EXISTS idx_quotation_activity_company_time
    ON public.quotation_activity_events (company_id, created_at DESC, id);

ALTER TABLE public.quotation_activity_events ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.quotation_activity_events FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.quotation_activity_events TO authenticated;
GRANT ALL ON TABLE public.quotation_activity_events TO service_role;

DROP POLICY IF EXISTS quotation_activity_select_member ON public.quotation_activity_events;
CREATE POLICY quotation_activity_select_member
    ON public.quotation_activity_events
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

CREATE OR REPLACE FUNCTION public.block_append_only_mutations()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    RAISE EXCEPTION 'Append-only ledger records cannot be modified or deleted.'
        USING ERRCODE = '42501';
END;
$$;

REVOKE ALL ON FUNCTION public.block_append_only_mutations() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_quotation_payments_immutable ON public.quotation_payments;
CREATE TRIGGER trg_quotation_payments_immutable
    BEFORE UPDATE OR DELETE ON public.quotation_payments
    FOR EACH ROW
    EXECUTE FUNCTION public.block_append_only_mutations();

DROP TRIGGER IF EXISTS trg_quotation_payment_notes_immutable ON public.quotation_payment_notes;
CREATE TRIGGER trg_quotation_payment_notes_immutable
    BEFORE UPDATE OR DELETE ON public.quotation_payment_notes
    FOR EACH ROW
    EXECUTE FUNCTION public.block_append_only_mutations();

DROP TRIGGER IF EXISTS trg_quotation_activity_immutable ON public.quotation_activity_events;
CREATE TRIGGER trg_quotation_activity_immutable
    BEFORE UPDATE OR DELETE ON public.quotation_activity_events
    FOR EACH ROW
    EXECUTE FUNCTION public.block_append_only_mutations();

-- =============================================================================
-- 5. Strengthened Quotation & Child-Row Immutability Guards
-- =============================================================================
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
    IF NEW.root_quotation_id IS DISTINCT FROM OLD.root_quotation_id THEN
        RAISE EXCEPTION 'Quotation root_quotation_id is immutable.' USING ERRCODE = '42501';
    END IF;
    IF NEW.parent_quotation_id IS DISTINCT FROM OLD.parent_quotation_id THEN
        RAISE EXCEPTION 'Quotation parent_quotation_id is immutable.' USING ERRCODE = '42501';
    END IF;
    IF NEW.revision_number IS DISTINCT FROM OLD.revision_number THEN
        RAISE EXCEPTION 'Quotation revision_number is immutable.' USING ERRCODE = '42501';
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

    -- Once finalized or moved out of draft, customer/financial/terms content is immutable
    IF OLD.is_finalized = true OR OLD.status <> 'draft' THEN
        IF NEW.customer_id IS DISTINCT FROM OLD.customer_id
           OR NEW.title IS DISTINCT FROM OLD.title
           OR NEW.project_name IS DISTINCT FROM OLD.project_name
           OR NEW.reference_number IS DISTINCT FROM OLD.reference_number
           OR NEW.quotation_date IS DISTINCT FROM OLD.quotation_date
           OR NEW.validity_date IS DISTINCT FROM OLD.validity_date
           OR NEW.currency_code IS DISTINCT FROM OLD.currency_code
           OR NEW.customer_type_snapshot IS DISTINCT FROM OLD.customer_type_snapshot
           OR NEW.customer_name_snapshot IS DISTINCT FROM OLD.customer_name_snapshot
           OR NEW.customer_business_name_snapshot IS DISTINCT FROM OLD.customer_business_name_snapshot
           OR NEW.customer_contact_person_snapshot IS DISTINCT FROM OLD.customer_contact_person_snapshot
           OR NEW.customer_email_snapshot IS DISTINCT FROM OLD.customer_email_snapshot
           OR NEW.customer_phone_snapshot IS DISTINCT FROM OLD.customer_phone_snapshot
           OR NEW.customer_billing_address_snapshot IS DISTINCT FROM OLD.customer_billing_address_snapshot
           OR NEW.customer_site_address_snapshot IS DISTINCT FROM OLD.customer_site_address_snapshot
           OR NEW.customer_city_snapshot IS DISTINCT FROM OLD.customer_city_snapshot
           OR NEW.customer_state_snapshot IS DISTINCT FROM OLD.customer_state_snapshot
           OR NEW.customer_postal_code_snapshot IS DISTINCT FROM OLD.customer_postal_code_snapshot
           OR NEW.customer_country_snapshot IS DISTINCT FROM OLD.customer_country_snapshot
           OR NEW.customer_tax_id_snapshot IS DISTINCT FROM OLD.customer_tax_id_snapshot
           OR NEW.company_state IS DISTINCT FROM OLD.company_state
           OR NEW.place_of_supply_state IS DISTINCT FROM OLD.place_of_supply_state
           OR NEW.gst_pricing_mode IS DISTINCT FROM OLD.gst_pricing_mode
           OR NEW.tax_mode IS DISTINCT FROM OLD.tax_mode
           OR NEW.resolved_tax_supply IS DISTINCT FROM OLD.resolved_tax_supply
           OR NEW.discount_type IS DISTINCT FROM OLD.discount_type
           OR NEW.discount_value IS DISTINCT FROM OLD.discount_value
           OR NEW.gross_subtotal IS DISTINCT FROM OLD.gross_subtotal
           OR NEW.item_discount_total IS DISTINCT FROM OLD.item_discount_total
           OR NEW.net_before_quote_discount IS DISTINCT FROM OLD.net_before_quote_discount
           OR NEW.quote_discount_amount IS DISTINCT FROM OLD.quote_discount_amount
           OR NEW.taxable_amount IS DISTINCT FROM OLD.taxable_amount
           OR NEW.tax_amount IS DISTINCT FROM OLD.tax_amount
           OR NEW.cgst_amount IS DISTINCT FROM OLD.cgst_amount
           OR NEW.sgst_amount IS DISTINCT FROM OLD.sgst_amount
           OR NEW.igst_amount IS DISTINCT FROM OLD.igst_amount
           OR NEW.grand_total IS DISTINCT FROM OLD.grand_total
           OR NEW.requested_advance_type IS DISTINCT FROM OLD.requested_advance_type
           OR NEW.requested_advance_value IS DISTINCT FROM OLD.requested_advance_value
           OR NEW.requested_advance_amount IS DISTINCT FROM OLD.requested_advance_amount
           OR NEW.payment_terms IS DISTINCT FROM OLD.payment_terms
           OR NEW.terms_and_conditions IS DISTINCT FROM OLD.terms_and_conditions
           OR NEW.customer_notes IS DISTINCT FROM OLD.customer_notes
           OR NEW.template_id IS DISTINCT FROM OLD.template_id
           OR NEW.template_version IS DISTINCT FROM OLD.template_version
           OR (OLD.is_finalized = true AND NEW.is_finalized IS DISTINCT FROM OLD.is_finalized)
           OR (OLD.finalized_at IS NOT NULL AND NEW.finalized_at IS DISTINCT FROM OLD.finalized_at)
           OR (OLD.finalized_by IS NOT NULL AND NEW.finalized_by IS DISTINCT FROM OLD.finalized_by)
           OR (OLD.sent_at IS NOT NULL AND NEW.sent_at IS DISTINCT FROM OLD.sent_at)
           OR (OLD.sent_by IS NOT NULL AND NEW.sent_by IS DISTINCT FROM OLD.sent_by)
        THEN
            RAISE EXCEPTION 'Issued or finalized quotation financial and customer content is immutable; create a revision instead.'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_quotation_changes() FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.guard_non_draft_quotation_children()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_quote_id uuid := COALESCE(NEW.quotation_id, OLD.quotation_id);
    v_status text;
    v_finalized boolean;
BEGIN
    SELECT q.status, q.is_finalized
    INTO v_status, v_finalized
    FROM public.quotations q
    WHERE q.id = v_quote_id;

    IF v_status IS NOT NULL AND (v_status <> 'draft' OR v_finalized = true) THEN
        RAISE EXCEPTION 'Sections and line items of an issued or finalized quotation are immutable.'
            USING ERRCODE = '42501';
    END IF;

    RETURN COALESCE(NEW, OLD);
END;
$$;

REVOKE ALL ON FUNCTION public.guard_non_draft_quotation_children() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_quotation_sections_immutability ON public.quotation_sections;
CREATE TRIGGER trg_guard_quotation_sections_immutability
    BEFORE INSERT OR UPDATE OR DELETE ON public.quotation_sections
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_non_draft_quotation_children();

DROP TRIGGER IF EXISTS trg_guard_quotation_items_immutability ON public.quotation_items;
CREATE TRIGGER trg_guard_quotation_items_immutability
    BEFORE INSERT OR UPDATE OR DELETE ON public.quotation_items
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_non_draft_quotation_children();

-- =============================================================================
-- 6. Internal Helper for Append-Only Activity Logging
-- =============================================================================
CREATE OR REPLACE FUNCTION public._log_quotation_activity(
    p_company_id uuid,
    p_quotation_id uuid,
    p_event_type text,
    p_actor_user_id uuid,
    p_metadata jsonb DEFAULT '{}'::jsonb
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.quotation_activity_events (
        company_id, quotation_id, event_type, actor_user_id, metadata
    )
    VALUES (
        p_company_id,
        p_quotation_id,
        p_event_type,
        p_actor_user_id,
        COALESCE(p_metadata, '{}'::jsonb)
    );
END;
$$;

REVOKE ALL ON FUNCTION public._log_quotation_activity(uuid, uuid, text, uuid, jsonb) FROM PUBLIC, anon, authenticated;

-- =============================================================================
-- 7. Upgrade save_quotation_draft() with Requested Advance, Archive/Finalized Guard & Activity Log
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
    v_adv_type text;
    v_adv_val numeric(14, 2);
    v_adv_amount numeric(14, 2);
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
    v_quote_date := COALESCE(NULLIF(p_header->>'quotation_date', '')::date, public.get_company_business_date(p_company_id));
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

    v_adv_type := COALESCE(NULLIF(p_header->>'requested_advance_type', ''), 'none');
    IF v_adv_type NOT IN ('none', 'fixed', 'percentage') THEN
        RAISE EXCEPTION 'Invalid requested_advance_type.' USING ERRCODE = '22023';
    END IF;
    v_adv_val := round(COALESCE(NULLIF(btrim(COALESCE(p_header->>'requested_advance_value', '')), '')::numeric, 0.00), 2);
    IF v_adv_val < 0 THEN
        RAISE EXCEPTION 'Requested advance value cannot be negative.' USING ERRCODE = '22023';
    END IF;
    IF v_adv_type = 'none' THEN
        v_adv_val := 0.00;
    ELSIF v_adv_type = 'percentage' AND v_adv_val > 100.00 THEN
        RAISE EXCEPTION 'Requested advance percentage cannot exceed 100%%.' USING ERRCODE = '22023';
    END IF;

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

    v_norm_c_state := regexp_replace(lower(COALESCE(v_company_state, '')), '\s+', ' ', 'g');
    v_norm_p_state := regexp_replace(lower(COALESCE(v_place_of_supply, '')), '\s+', ' ', 'g');

    IF p_quotation_id IS NULL THEN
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
        v_norm_p_state := regexp_replace(lower(COALESCE(v_place_of_supply, '')), '\s+', ' ', 'g');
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
        IF v_existing.status <> 'draft' OR v_existing.is_active = false OR v_existing.is_finalized = true THEN
            RAISE EXCEPTION 'Only active unfinalized draft quotations can be modified.' USING ERRCODE = '42501';
        END IF;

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
            IF v_customer_id <> v_existing.customer_id AND v_place_of_supply IS NULL THEN
                v_place_of_supply := NULLIF(btrim(COALESCE(v_cust.state, '')), '');
                v_norm_p_state := regexp_replace(lower(COALESCE(v_place_of_supply, '')), '\s+', ' ', 'g');
            END IF;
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
        END IF;
    END IF;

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

    -- Authoritative requested advance calculation
    IF v_adv_type = 'none' THEN
        v_adv_amount := 0.00;
    ELSIF v_adv_type = 'fixed' THEN
        IF v_adv_val > v_grand_total THEN
            RAISE EXCEPTION 'Requested advance fixed amount cannot exceed quotation grand total.'
                USING ERRCODE = '22023';
        END IF;
        v_adv_amount := v_adv_val;
    ELSE
        v_adv_amount := round((v_grand_total * v_adv_val) / 100.0, 2);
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
        v_quote_id := gen_random_uuid();

        INSERT INTO public.quotations (
            id, company_id, customer_id, quotation_number, financial_year, sequence_number,
            status, version, revision_number, root_quotation_id, is_latest_revision,
            source_type, title, project_name, reference_number,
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
            requested_advance_type, requested_advance_value, requested_advance_amount,
            total_received, outstanding_balance,
            payment_terms, terms_and_conditions, customer_notes,
            created_by, updated_by
        )
        VALUES (
            v_quote_id, p_company_id, v_customer_id, v_quote_number, v_fy_label, v_seq_num,
            'draft', 1, 1, v_quote_id, true,
            'manual', btrim(p_header->>'title'),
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
            v_adv_type, v_adv_val, v_adv_amount,
            0.00, v_grand_total,
            NULLIF(btrim(COALESCE(p_header->>'payment_terms', '')), ''),
            COALESCE(NULLIF(btrim(COALESCE(p_header->>'terms_and_conditions', '')), ''), v_comp.terms_and_conditions),
            NULLIF(btrim(COALESCE(p_header->>'customer_notes', '')), ''),
            v_user_id, v_user_id
        );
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
            requested_advance_type = v_adv_type,
            requested_advance_value = v_adv_val,
            requested_advance_amount = v_adv_amount,
            outstanding_balance = v_grand_total - COALESCE(v_existing.total_received, 0.00),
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

    PERFORM public._log_quotation_activity(
        p_company_id,
        v_quote_id,
        CASE
            WHEN p_quotation_id IS NULL AND NULLIF(btrim(COALESCE(p_header->>'duplicated_from_quotation_id', '')), '') IS NOT NULL
                THEN 'quotation_duplicated'
            WHEN p_quotation_id IS NULL
                THEN 'quotation_created'
            ELSE 'draft_updated'
        END,
        v_user_id,
        jsonb_build_object(
            'quotation_number', v_quote_number,
            'version', v_new_version,
            'grand_total', v_grand_total,
            'requested_advance_amount', v_adv_amount,
            'duplicated_from_quotation_id', NULLIF(btrim(COALESCE(p_header->>'duplicated_from_quotation_id', '')), '')
        )
    );

    RETURN jsonb_build_object(
        'id', v_quote_id,
        'quotation_number', v_quote_number,
        'version', v_new_version
    );
END;
$$;

REVOKE ALL ON FUNCTION public.save_quotation_draft(uuid, uuid, integer, jsonb, jsonb, jsonb, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_quotation_draft(uuid, uuid, integer, jsonb, jsonb, jsonb, text) TO authenticated;

-- =============================================================================
-- 8. Activity Logging Updates on Existing Archive & Template RPCs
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
    v_existing public.quotations;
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

    SELECT * INTO v_existing
    FROM public.quotations q
    WHERE q.id = p_quotation_id
      AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.is_active = p_is_active THEN
        RETURN v_existing;
    END IF;

    UPDATE public.quotations
    SET is_active = p_is_active,
        updated_by = v_user_id
    WHERE id = p_quotation_id
      AND company_id = p_company_id
    RETURNING * INTO v_updated;

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        CASE WHEN p_is_active THEN 'quotation_restored' ELSE 'quotation_archived' END,
        v_user_id,
        jsonb_build_object('quotation_number', v_updated.quotation_number, 'status', v_updated.status)
    );

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.set_quotation_active_state(uuid, uuid, boolean) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_quotation_active_state(uuid, uuid, boolean) TO authenticated;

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

    IF v_existing.status <> 'draft' OR v_existing.is_active = false OR v_existing.is_finalized = true THEN
        RAISE EXCEPTION 'Only active unfinalized draft quotations may change document templates.'
            USING ERRCODE = '42501';
    END IF;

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

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        'template_assigned',
        v_user_id,
        jsonb_build_object(
            'template_id', v_template.id,
            'template_name', v_template.name,
            'template_version', v_template.template_version,
            'version', v_updated.version
        )
    );

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.set_quotation_document_template(uuid, uuid, uuid, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.set_quotation_document_template(uuid, uuid, uuid, integer) TO authenticated;

-- =============================================================================
-- 9. Quotation Lifecycle Transitions, Revisions & Duplication RPCs
-- =============================================================================
CREATE OR REPLACE FUNCTION public.transition_quotation_status(
    p_company_id uuid,
    p_quotation_id uuid,
    p_target_status text,
    p_expected_version integer,
    p_reason text DEFAULT NULL
)
RETURNS public.quotations
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_existing public.quotations;
    v_updated public.quotations;
    v_now timestamptz := timezone('utc', now());
    v_clean_reason text := NULLIF(btrim(COALESCE(p_reason, '')), '');
    v_event_type text;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF p_target_status NOT IN ('accepted', 'rejected', 'expired') THEN
        RAISE EXCEPTION 'Invalid lifecycle target status: %. Use finalization to mark a draft as sent.', p_target_status
            USING ERRCODE = '22023';
    END IF;

    -- Owner/Admin handle acceptance and rejection; Estimators may mark overdue sent quotes expired
    IF p_target_status IN ('accepted', 'rejected') THEN
        IF NOT public.is_company_admin(p_company_id) THEN
            RAISE EXCEPTION 'Only company owners and admins may mark quotations accepted or rejected.'
                USING ERRCODE = '42501';
        END IF;
    ELSE
        IF NOT public.can_edit_company_quotations(p_company_id) THEN
            RAISE EXCEPTION 'Insufficient company permissions for lifecycle transition.'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    SELECT * INTO v_existing
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_existing.is_active = false THEN
        RAISE EXCEPTION 'Archived quotations cannot change lifecycle status; restore first.'
            USING ERRCODE = '42501';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version < 1 OR v_existing.version <> p_expected_version THEN
        RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
            p_expected_version, v_existing.version
            USING ERRCODE = '40001';
    END IF;

    -- Explicit allowed transitions from 'sent' only
    IF v_existing.status <> 'sent' THEN
        RAISE EXCEPTION 'Cannot transition quotation from status % to %.',
            v_existing.status, p_target_status
            USING ERRCODE = '42501';
    END IF;

    UPDATE public.quotations
    SET status = p_target_status,
        version = v_existing.version + 1,
        accepted_at = CASE WHEN p_target_status = 'accepted' THEN v_now ELSE accepted_at END,
        accepted_by = CASE WHEN p_target_status = 'accepted' THEN v_user_id ELSE accepted_by END,
        rejected_at = CASE WHEN p_target_status = 'rejected' THEN v_now ELSE rejected_at END,
        rejected_by = CASE WHEN p_target_status = 'rejected' THEN v_user_id ELSE rejected_by END,
        expired_at = CASE WHEN p_target_status = 'expired' THEN v_now ELSE expired_at END,
        expired_by = CASE WHEN p_target_status = 'expired' THEN v_user_id ELSE expired_by END,
        lifecycle_reason = COALESCE(v_clean_reason, lifecycle_reason),
        updated_by = v_user_id
    WHERE id = p_quotation_id AND company_id = p_company_id
    RETURNING * INTO v_updated;

    v_event_type := CASE p_target_status
        WHEN 'accepted' THEN 'quotation_accepted'
        WHEN 'rejected' THEN 'quotation_rejected'
        ELSE 'quotation_expired'
    END;

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        v_event_type,
        v_user_id,
        jsonb_build_object(
            'from_status', v_existing.status,
            'to_status', p_target_status,
            'version', v_updated.version,
            'reason', v_clean_reason
        )
    );

    RETURN v_updated;
END;
$$;

REVOKE ALL ON FUNCTION public.transition_quotation_status(uuid, uuid, text, integer, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.transition_quotation_status(uuid, uuid, text, integer, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.create_quotation_revision(
    p_company_id uuid,
    p_quotation_id uuid,
    p_expected_version integer
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_source public.quotations;
    v_root public.quotations;
    v_next_rev integer;
    v_new_id uuid := gen_random_uuid();
    v_new_number text;
    v_sec record;
    v_new_sec_id uuid;
    v_sec_map jsonb := '{}'::jsonb;
    v_item record;
    v_notes text;
    v_now timestamptz := timezone('utc', now());
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_quotations(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners, admins, and estimators can create quotation revisions.'
            USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_source
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    IF v_source.is_active = false THEN
        RAISE EXCEPTION 'Archived quotations cannot be revised; restore first.' USING ERRCODE = '42501';
    END IF;

    IF p_expected_version IS NULL OR p_expected_version < 1 OR v_source.version <> p_expected_version THEN
        RAISE EXCEPTION 'Quotation concurrency conflict: expected version %, current version %.',
            p_expected_version, v_source.version
            USING ERRCODE = '40001';
    END IF;

    IF v_source.status = 'draft' THEN
        RAISE EXCEPTION 'Draft quotations can be edited directly without creating a new revision.'
            USING ERRCODE = '42501';
    END IF;

    IF v_source.status = 'superseded' THEN
        RAISE EXCEPTION 'Cannot revise a superseded revision; revise the active revision instead.'
            USING ERRCODE = '42501';
    END IF;

    IF v_source.is_latest_revision = false THEN
        RAISE EXCEPTION 'Only the latest revision in the family can be revised.'
            USING ERRCODE = '42501';
    END IF;

    -- Serialize concurrent revision allocation across the quotation family
    SELECT * INTO v_root
    FROM public.quotations r
    WHERE r.id = v_source.root_quotation_id AND r.company_id = p_company_id
    FOR UPDATE;

    SELECT COALESCE(MAX(q.revision_number), 0) + 1
    INTO v_next_rev
    FROM public.quotations q
    WHERE q.company_id = p_company_id
      AND q.root_quotation_id = v_source.root_quotation_id;

    v_new_number := left(v_root.quotation_number, 56) || '-R' || v_next_rev::text;

    -- Ensure only one latest revision marker in the family
    UPDATE public.quotations
    SET is_latest_revision = false
    WHERE company_id = p_company_id
      AND root_quotation_id = v_source.root_quotation_id
      AND is_latest_revision = true;

    INSERT INTO public.quotations (
        id, company_id, customer_id, quotation_number, financial_year, sequence_number,
        status, version, revision_number, parent_quotation_id, root_quotation_id, is_latest_revision,
        template_id, template_version, source_type, title, project_name, reference_number,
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
        requested_advance_type, requested_advance_value, requested_advance_amount,
        total_received, outstanding_balance,
        payment_terms, terms_and_conditions, customer_notes,
        created_by, updated_by
    )
    VALUES (
        v_new_id, p_company_id, v_source.customer_id, v_new_number, v_source.financial_year, v_source.sequence_number,
        'draft', 1, v_next_rev, v_source.id, v_source.root_quotation_id, true,
        v_source.template_id, v_source.template_version, v_source.source_type, v_source.title, v_source.project_name, v_source.reference_number,
        public.get_company_business_date(p_company_id),
        CASE WHEN v_source.validity_date IS NOT NULL
             THEN public.get_company_business_date(p_company_id) + (v_source.validity_date - v_source.quotation_date)
             ELSE NULL
        END,
        v_source.currency_code,
        v_source.customer_type_snapshot, v_source.customer_name_snapshot, v_source.customer_business_name_snapshot,
        v_source.customer_contact_person_snapshot, v_source.customer_email_snapshot, v_source.customer_phone_snapshot,
        v_source.customer_billing_address_snapshot, v_source.customer_site_address_snapshot,
        v_source.customer_city_snapshot, v_source.customer_state_snapshot, v_source.customer_postal_code_snapshot,
        v_source.customer_country_snapshot, v_source.customer_tax_id_snapshot,
        v_source.company_state, v_source.place_of_supply_state, v_source.gst_pricing_mode, v_source.tax_mode, v_source.resolved_tax_supply,
        v_source.discount_type, v_source.discount_value, v_source.gross_subtotal, v_source.item_discount_total,
        v_source.net_before_quote_discount, v_source.quote_discount_amount, v_source.taxable_amount,
        v_source.tax_amount, v_source.cgst_amount, v_source.sgst_amount, v_source.igst_amount, v_source.grand_total,
        v_source.requested_advance_type, v_source.requested_advance_value, v_source.requested_advance_amount,
        0.00, v_source.grand_total,
        v_source.payment_terms, v_source.terms_and_conditions, v_source.customer_notes,
        v_user_id, v_user_id
    );

    -- Creating an unissued draft revision must NEVER prematurely supersede an issued quotation.
    -- Any open unpaid 'sent' source quotation stays active until the new revision is finalized.
    UPDATE public.quotations
    SET version = v_source.version + 1,
        updated_by = v_user_id
    WHERE id = v_source.id AND company_id = p_company_id;

    -- Clone sections cleanly & map old section_id -> new section_id
    FOR v_sec IN
        SELECT * FROM public.quotation_sections
        WHERE company_id = p_company_id AND quotation_id = v_source.id
        ORDER BY sort_order ASC, id ASC
    LOOP
        v_new_sec_id := gen_random_uuid();
        v_sec_map := v_sec_map || jsonb_build_object(v_sec.id::text, v_new_sec_id::text);
        INSERT INTO public.quotation_sections (id, company_id, quotation_id, title, description, sort_order)
        VALUES (v_new_sec_id, p_company_id, v_new_id, v_sec.title, v_sec.description, v_sec.sort_order);
    END LOOP;

    FOR v_item IN
        SELECT * FROM public.quotation_items
        WHERE company_id = p_company_id AND quotation_id = v_source.id
        ORDER BY sort_order ASC, id ASC
    LOOP
        INSERT INTO public.quotation_items (
            id, company_id, quotation_id, section_id, item_type, material_id, service_id,
            item_code, name, description, hsn_sac_code, unit_name, unit_symbol,
            quantity, unit_price, discount_type, discount_value, tax_treatment, gst_rate,
            line_gross, line_item_discount, line_net_amount, line_quote_discount,
            line_taxable_amount, line_tax_amount, line_total, sort_order
        )
        VALUES (
            gen_random_uuid(), p_company_id, v_new_id,
            CASE WHEN v_item.section_id IS NOT NULL THEN (v_sec_map->>v_item.section_id::text)::uuid ELSE NULL END,
            v_item.item_type, v_item.material_id, v_item.service_id,
            v_item.item_code, v_item.name, v_item.description, v_item.hsn_sac_code, v_item.unit_name, v_item.unit_symbol,
            v_item.quantity, v_item.unit_price, v_item.discount_type, v_item.discount_value, v_item.tax_treatment, v_item.gst_rate,
            v_item.line_gross, v_item.line_item_discount, v_item.line_net_amount, v_item.line_quote_discount,
            v_item.line_taxable_amount, v_item.line_tax_amount, v_item.line_total, v_item.sort_order
        );
    END LOOP;

    SELECT notes INTO v_notes
    FROM public.quotation_internal_notes
    WHERE company_id = p_company_id AND quotation_id = v_source.id;
    IF v_notes IS NOT NULL THEN
        INSERT INTO public.quotation_internal_notes (quotation_id, company_id, notes, updated_by)
        VALUES (v_new_id, p_company_id, v_notes, v_user_id);
    END IF;

    PERFORM public._log_quotation_activity(
        p_company_id,
        v_new_id,
        'revision_created',
        v_user_id,
        jsonb_build_object(
            'source_quotation_id', v_source.id,
            'source_quotation_number', v_source.quotation_number,
            'revision_number', v_next_rev,
            'source_status_preserved', true
        )
    );

    RETURN jsonb_build_object(
        'id', v_new_id,
        'quotation_number', v_new_number,
        'revision_number', v_next_rev,
        'root_quotation_id', v_source.root_quotation_id
    );
END;
$$;

REVOKE ALL ON FUNCTION public.create_quotation_revision(uuid, uuid, integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.create_quotation_revision(uuid, uuid, integer) TO authenticated;

-- =============================================================================
-- 10. Payment Recording & Reversal RPCs (Owner & Admin Only; Concurrency-Safe)
-- =============================================================================
CREATE OR REPLACE FUNCTION public.record_quotation_payment(
    p_company_id uuid,
    p_quotation_id uuid,
    p_amount numeric,
    p_payment_date date,
    p_payment_category text,
    p_payment_method text,
    p_idempotency_key text,
    p_reference_number text DEFAULT NULL,
    p_notes text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_quote public.quotations;
    v_existing_pay public.quotation_payments;
    v_existing_notes text;
    v_clean_key text := NULLIF(btrim(COALESCE(p_idempotency_key, '')), '');
    v_clean_ref text := NULLIF(btrim(COALESCE(p_reference_number, '')), '');
    v_clean_notes text := NULLIF(btrim(COALESCE(p_notes, '')), '');
    v_eff_date date := COALESCE(p_payment_date, public.get_company_business_date(p_company_id));
    v_amt numeric(14, 2) := round(COALESCE(p_amount, -1), 2);
    v_pay_id uuid;
    v_new_received numeric(14, 2);
    v_new_balance numeric(14, 2);
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may record payments.'
            USING ERRCODE = '42501';
    END IF;

    IF v_clean_key IS NULL OR char_length(v_clean_key) > 128 THEN
        RAISE EXCEPTION 'Valid idempotency_key is required.' USING ERRCODE = '22023';
    END IF;

    IF v_amt <= 0 THEN
        RAISE EXCEPTION 'Payment amount must be greater than zero.' USING ERRCODE = '22023';
    END IF;

    IF p_payment_category NOT IN ('advance', 'milestone', 'balance', 'final', 'other') THEN
        RAISE EXCEPTION 'Invalid payment_category.' USING ERRCODE = '22023';
    END IF;

    IF p_payment_method NOT IN ('bank_transfer', 'upi', 'cheque', 'cash', 'card', 'other') THEN
        RAISE EXCEPTION 'Invalid payment_method.' USING ERRCODE = '22023';
    END IF;

    -- Lock quotation header row to serialize concurrent payment recordings safely
    SELECT * INTO v_quote
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    -- Retry-safe idempotency return if identical parameters match committed payment
    SELECT * INTO v_existing_pay
    FROM public.quotation_payments qp
    WHERE qp.company_id = p_company_id
      AND qp.quotation_id = p_quotation_id
      AND qp.idempotency_key = v_clean_key;

    IF FOUND THEN
        SELECT qpn.notes INTO v_existing_notes
        FROM public.quotation_payment_notes qpn
        WHERE qpn.company_id = p_company_id
          AND qpn.payment_id = v_existing_pay.id;

        IF v_existing_pay.entry_type = 'payment'
           AND v_existing_pay.amount = v_amt
           AND v_existing_pay.payment_category = p_payment_category
           AND v_existing_pay.payment_method = p_payment_method
           AND v_existing_pay.payment_date = v_eff_date
           AND v_existing_pay.reference_number IS NOT DISTINCT FROM v_clean_ref
           AND v_existing_notes IS NOT DISTINCT FROM v_clean_notes THEN
            RETURN jsonb_build_object(
                'payment_id', v_existing_pay.id,
                'quotation_id', v_quote.id,
                'total_received', v_quote.total_received,
                'outstanding_balance', v_quote.outstanding_balance,
                'idempotent_replay', true
            );
        END IF;
        RAISE EXCEPTION 'Idempotency key already used with different payment parameters.'
            USING ERRCODE = '23505';
    END IF;

    IF v_quote.is_active = false THEN
        RAISE EXCEPTION 'Cannot record payments on an archived quotation.' USING ERRCODE = '42501';
    END IF;

    IF v_quote.status NOT IN ('sent', 'accepted') THEN
        RAISE EXCEPTION 'Payments can only be recorded on sent or accepted quotations (current status: %).',
            v_quote.status
            USING ERRCODE = '42501';
    END IF;

    v_new_received := v_quote.total_received + v_amt;
    IF v_new_received > v_quote.grand_total THEN
        RAISE EXCEPTION 'Payment exceeds outstanding quotation balance (grand total %, already received %).',
            v_quote.grand_total, v_quote.total_received
            USING ERRCODE = '22023';
    END IF;
    v_new_balance := v_quote.grand_total - v_new_received;

    INSERT INTO public.quotation_payments (
        company_id, quotation_id, entry_type, amount, payment_date,
        payment_category, payment_method, reference_number,
        idempotency_key, recorded_by
    )
    VALUES (
        p_company_id, p_quotation_id, 'payment', v_amt, v_eff_date,
        p_payment_category, p_payment_method, v_clean_ref,
        v_clean_key, v_user_id
    )
    RETURNING id INTO v_pay_id;

    IF v_clean_notes IS NOT NULL THEN
        INSERT INTO public.quotation_payment_notes (payment_id, company_id, notes)
        VALUES (v_pay_id, p_company_id, v_clean_notes);
    END IF;

    UPDATE public.quotations
    SET total_received = v_new_received,
        outstanding_balance = v_new_balance,
        version = v_quote.version + 1,
        updated_by = v_user_id
    WHERE id = p_quotation_id AND company_id = p_company_id;

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        'payment_recorded',
        v_user_id,
        jsonb_build_object(
            'payment_id', v_pay_id,
            'amount', v_amt,
            'payment_category', p_payment_category,
            'payment_method', p_payment_method,
            'total_received', v_new_received,
            'outstanding_balance', v_new_balance
        )
    );

    RETURN jsonb_build_object(
        'payment_id', v_pay_id,
        'quotation_id', v_quote.id,
        'total_received', v_new_received,
        'outstanding_balance', v_new_balance,
        'idempotent_replay', false
    );
END;
$$;

REVOKE ALL ON FUNCTION public.record_quotation_payment(uuid, uuid, numeric, date, text, text, text, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_quotation_payment(uuid, uuid, numeric, date, text, text, text, text, text) TO authenticated;

CREATE OR REPLACE FUNCTION public.reverse_quotation_payment(
    p_company_id uuid,
    p_quotation_id uuid,
    p_payment_id uuid,
    p_idempotency_key text,
    p_reason text DEFAULT NULL
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_quote public.quotations;
    v_target public.quotation_payments;
    v_existing_rev public.quotation_payments;
    v_existing_notes text;
    v_clean_key text := NULLIF(btrim(COALESCE(p_idempotency_key, '')), '');
    v_clean_reason text := NULLIF(btrim(COALESCE(p_reason, '')), '');
    v_rev_id uuid;
    v_new_received numeric(14, 2);
    v_new_balance numeric(14, 2);
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may reverse payments.'
            USING ERRCODE = '42501';
    END IF;

    IF v_clean_key IS NULL OR char_length(v_clean_key) > 128 THEN
        RAISE EXCEPTION 'Valid idempotency_key is required.' USING ERRCODE = '22023';
    END IF;

    SELECT * INTO v_quote
    FROM public.quotations q
    WHERE q.id = p_quotation_id AND q.company_id = p_company_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Quotation not found.' USING ERRCODE = 'P0002';
    END IF;

    SELECT * INTO v_existing_rev
    FROM public.quotation_payments qp
    WHERE qp.company_id = p_company_id
      AND qp.quotation_id = p_quotation_id
      AND qp.idempotency_key = v_clean_key;

    IF FOUND THEN
        SELECT qpn.notes INTO v_existing_notes
        FROM public.quotation_payment_notes qpn
        WHERE qpn.company_id = p_company_id
          AND qpn.payment_id = v_existing_rev.id;

        IF v_existing_rev.entry_type = 'reversal'
           AND v_existing_rev.reversed_payment_id = p_payment_id
           AND v_existing_notes IS NOT DISTINCT FROM v_clean_reason THEN
            RETURN jsonb_build_object(
                'reversal_id', v_existing_rev.id,
                'reversed_payment_id', p_payment_id,
                'quotation_id', v_quote.id,
                'total_received', v_quote.total_received,
                'outstanding_balance', v_quote.outstanding_balance,
                'idempotent_replay', true
            );
        END IF;
        RAISE EXCEPTION 'Idempotency key already used for a different payment entry.' USING ERRCODE = '23505';
    END IF;

    IF v_quote.is_active = false THEN
        RAISE EXCEPTION 'Cannot reverse payments on an archived quotation.' USING ERRCODE = '42501';
    END IF;

    SELECT * INTO v_target
    FROM public.quotation_payments qp
    WHERE qp.id = p_payment_id
      AND qp.company_id = p_company_id
      AND qp.quotation_id = p_quotation_id
      AND qp.entry_type = 'payment';

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Original payment entry not found for this quotation.' USING ERRCODE = 'P0002';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.quotation_payments qp
        WHERE qp.company_id = p_company_id
          AND qp.reversed_payment_id = p_payment_id
    ) THEN
        RAISE EXCEPTION 'This payment has already been reversed.' USING ERRCODE = '23505';
    END IF;

    v_new_received := v_quote.total_received - v_target.amount;
    IF v_new_received < 0 THEN
        RAISE EXCEPTION 'Reversal would produce negative total_received.' USING ERRCODE = '22023';
    END IF;
    v_new_balance := v_quote.grand_total - v_new_received;

    INSERT INTO public.quotation_payments (
        company_id, quotation_id, entry_type, reversed_payment_id, amount, payment_date,
        payment_category, payment_method, reference_number,
        idempotency_key, recorded_by
    )
    VALUES (
        p_company_id, p_quotation_id, 'reversal', p_payment_id, v_target.amount,
        public.get_company_business_date(p_company_id),
        v_target.payment_category, v_target.payment_method, v_target.reference_number,
        v_clean_key, v_user_id
    )
    RETURNING id INTO v_rev_id;

    IF v_clean_reason IS NOT NULL THEN
        INSERT INTO public.quotation_payment_notes (payment_id, company_id, notes)
        VALUES (v_rev_id, p_company_id, v_clean_reason);
    END IF;

    UPDATE public.quotations
    SET total_received = v_new_received,
        outstanding_balance = v_new_balance,
        version = v_quote.version + 1,
        updated_by = v_user_id
    WHERE id = p_quotation_id AND company_id = p_company_id;

    PERFORM public._log_quotation_activity(
        p_company_id,
        p_quotation_id,
        'payment_reversed',
        v_user_id,
        jsonb_build_object(
            'reversal_id', v_rev_id,
            'reversed_payment_id', p_payment_id,
            'amount', v_target.amount,
            'has_reason', (v_clean_reason IS NOT NULL),
            'total_received', v_new_received,
            'outstanding_balance', v_new_balance
        )
    );

    RETURN jsonb_build_object(
        'reversal_id', v_rev_id,
        'reversed_payment_id', p_payment_id,
        'quotation_id', v_quote.id,
        'total_received', v_new_received,
        'outstanding_balance', v_new_balance,
        'idempotent_replay', false
    );
END;
$$;

REVOKE ALL ON FUNCTION public.reverse_quotation_payment(uuid, uuid, uuid, text, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reverse_quotation_payment(uuid, uuid, uuid, text, text) TO authenticated;

-- =============================================================================
-- 11. Efficient Server-Side Multi-Currency Dashboard Metrics RPC
-- =============================================================================
CREATE OR REPLACE FUNCTION public.get_quotation_dashboard_metrics(p_company_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_biz_today date;
    v_counts jsonb;
    v_currencies jsonb;
    v_monthly jsonb;
    v_recent_quotes jsonb;
    v_recent_activity jsonb;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_member(p_company_id) THEN
        RAISE EXCEPTION 'Company membership required.' USING ERRCODE = '42501';
    END IF;

    v_biz_today := public.get_company_business_date(p_company_id);

    -- Exclude archived and superseded rows from active non-superseded totals so revisions never double-count
    SELECT jsonb_build_object(
        'total_quotations', COUNT(*) FILTER (WHERE is_active = true AND status <> 'superseded'),
        'draft_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'draft'),
        'sent_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'sent'),
        'accepted_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'accepted'),
        'rejected_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'rejected'),
        'expired_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'expired'),
        'overdue_sent_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'sent' AND validity_date IS NOT NULL AND validity_date < v_biz_today),
        'superseded_count', COUNT(*) FILTER (WHERE is_active = true AND status = 'superseded'),
        'archived_count', COUNT(*) FILTER (WHERE is_active = false),
        'acceptance_rate_pct', ROUND(
            (COUNT(*) FILTER (WHERE is_active = true AND status = 'accepted')::numeric * 100.0)
            / NULLIF(
                COUNT(*) FILTER (WHERE is_active = true AND status IN ('accepted', 'rejected', 'expired')),
                0
            ),
            2
        )
    )
    INTO v_counts
    FROM public.quotations
    WHERE company_id = p_company_id;

    -- Strict per-currency totals (never sum across currencies!)
    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'currency_code', sub.currency_code,
                'quoted_count', sub.quoted_count,
                'quoted_value', sub.quoted_value,
                'draft_value', sub.draft_value,
                'accepted_count', sub.accepted_count,
                'accepted_value', sub.accepted_value,
                'total_received', sub.total_received,
                'outstanding_balance', sub.outstanding_balance
            )
            ORDER BY sub.currency_code ASC
        ),
        '[]'::jsonb
    )
    INTO v_currencies
    FROM (
        SELECT
            currency_code,
            COUNT(*) FILTER (WHERE status IN ('sent', 'accepted', 'rejected', 'expired')) AS quoted_count,
            COALESCE(SUM(grand_total) FILTER (WHERE status IN ('sent', 'accepted', 'rejected', 'expired')), 0.00) AS quoted_value,
            COALESCE(SUM(grand_total) FILTER (WHERE status = 'draft'), 0.00) AS draft_value,
            COUNT(*) FILTER (WHERE status = 'accepted') AS accepted_count,
            COALESCE(SUM(grand_total) FILTER (WHERE status = 'accepted'), 0.00) AS accepted_value,
            COALESCE(SUM(total_received) FILTER (WHERE status <> 'superseded' OR total_received > 0), 0.00) AS total_received,
            COALESCE(SUM(outstanding_balance) FILTER (WHERE status IN ('sent', 'accepted')), 0.00) AS outstanding_balance
        FROM public.quotations
        WHERE company_id = p_company_id
          AND is_active = true
        GROUP BY currency_code
    ) sub;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'month', m.month_key,
                'currency_code', m.currency_code,
                'quotation_count', m.q_count,
                'accepted_count', m.acc_count,
                'quoted_value', m.q_val,
                'accepted_value', m.acc_val
            )
            ORDER BY m.month_key ASC, m.currency_code ASC
        ),
        '[]'::jsonb
    )
    INTO v_monthly
    FROM (
        SELECT
            to_char(date_trunc('month', quotation_date::timestamp), 'YYYY-MM') AS month_key,
            currency_code,
            COUNT(*) FILTER (WHERE status <> 'superseded') AS q_count,
            COUNT(*) FILTER (WHERE status = 'accepted') AS acc_count,
            COALESCE(SUM(grand_total) FILTER (WHERE status IN ('sent', 'accepted', 'rejected', 'expired')), 0.00) AS q_val,
            COALESCE(SUM(grand_total) FILTER (WHERE status = 'accepted'), 0.00) AS acc_val
        FROM public.quotations
        WHERE company_id = p_company_id
          AND is_active = true
          AND status <> 'superseded'
          AND quotation_date >= (date_trunc('month', v_biz_today::timestamp) - interval '5 months')::date
        GROUP BY to_char(date_trunc('month', quotation_date::timestamp), 'YYYY-MM'), currency_code
    ) m;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'id', rq.id,
                'quotation_number', rq.quotation_number,
                'revision_number', rq.revision_number,
                'title', rq.title,
                'customer_name', COALESCE(rq.customer_business_name_snapshot, rq.customer_name_snapshot),
                'status', rq.status,
                'quotation_date', rq.quotation_date,
                'validity_date', rq.validity_date,
                'currency_code', rq.currency_code,
                'grand_total', rq.grand_total,
                'total_received', rq.total_received,
                'outstanding_balance', rq.outstanding_balance
            )
        ),
        '[]'::jsonb
    )
    INTO v_recent_quotes
    FROM (
        SELECT id, quotation_number, revision_number, title,
               customer_business_name_snapshot, customer_name_snapshot,
               status, quotation_date, validity_date, currency_code,
               grand_total, total_received, outstanding_balance
        FROM public.quotations
        WHERE company_id = p_company_id
          AND is_active = true
          AND status <> 'superseded'
        ORDER BY updated_at DESC, created_at DESC
        LIMIT 6
    ) rq;

    SELECT COALESCE(
        jsonb_agg(
            jsonb_build_object(
                'id', act.id,
                'quotation_id', act.quotation_id,
                'quotation_number', act.quotation_number,
                'event_type', act.event_type,
                'actor_user_id', act.actor_user_id,
                'created_at', act.created_at,
                'metadata', act.metadata
            )
        ),
        '[]'::jsonb
    )
    INTO v_recent_activity
    FROM (
        SELECT e.id, e.quotation_id, q.quotation_number, e.event_type, e.actor_user_id, e.created_at, e.metadata
        FROM public.quotation_activity_events e
        JOIN public.quotations q ON q.id = e.quotation_id AND q.company_id = e.company_id
        WHERE e.company_id = p_company_id
        ORDER BY e.created_at DESC, e.id DESC
        LIMIT 10
    ) act;

    RETURN jsonb_build_object(
        'business_date', v_biz_today,
        'counts', v_counts,
        'currency_metrics', v_currencies,
        'monthly_trends', v_monthly,
        'recent_quotations', v_recent_quotes,
        'recent_activity', v_recent_activity
    );
END;
$$;

REVOKE ALL ON FUNCTION public.get_quotation_dashboard_metrics(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.get_quotation_dashboard_metrics(uuid) TO authenticated;

COMMIT;
