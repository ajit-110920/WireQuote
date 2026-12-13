-- Milestone 3.1 — Migration 0004: Multi-Tenant Customers Table, Grants, RLS & Role Safeguards
-- Apply order: 4 of 4 (after 0001, 0002, 0003)

BEGIN;

-- 1. Customers table scoped strictly to public.companies
CREATE TABLE IF NOT EXISTS public.customers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    customer_type text NOT NULL DEFAULT 'individual',
    name text NOT NULL,
    business_name text,
    contact_person text,
    email text,
    phone text,
    alternate_phone text,
    billing_address text,
    site_address text,
    city text,
    state text,
    postal_code text,
    country text NOT NULL DEFAULT 'India',
    tax_id text,
    notes text,
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    updated_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    CONSTRAINT chk_customers_type CHECK (customer_type IN ('individual', 'business')),
    CONSTRAINT chk_customers_name_length CHECK (char_length(btrim(name)) BETWEEN 1 AND 160),
    CONSTRAINT chk_customers_country_length CHECK (char_length(btrim(country)) BETWEEN 1 AND 100)
);

-- Indexes for tenant-scoped pagination, active/archived filtering, and sorting
CREATE INDEX IF NOT EXISTS idx_customers_company_active_name
    ON public.customers (company_id, is_active, name, id);

CREATE INDEX IF NOT EXISTS idx_customers_company_created_at
    ON public.customers (company_id, created_at DESC, id);

CREATE INDEX IF NOT EXISTS idx_customers_created_by
    ON public.customers (created_by);

DROP TRIGGER IF EXISTS trg_customers_updated_at ON public.customers;
CREATE TRIGGER trg_customers_updated_at
    BEFORE UPDATE ON public.customers
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- 2. Explicit least-privilege grants (permanent DELETE is intentionally omitted)
REVOKE ALL ON TABLE public.customers FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON TABLE public.customers TO authenticated;
GRANT ALL ON TABLE public.customers TO service_role;

-- 3. Role helper: owner, admin, and estimator can create/edit customers; viewer is read-only
CREATE OR REPLACE FUNCTION public.can_edit_company_customers(target_company_id uuid)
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

REVOKE ALL ON FUNCTION public.can_edit_company_customers(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.can_edit_company_customers(uuid) TO authenticated;

-- 4. Guard trigger: enforce immutable audit/tenant columns and restrict archive/restore to owner/admin
CREATE OR REPLACE FUNCTION public.guard_customer_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'Customer ID is immutable.' USING ERRCODE = '42501';
    END IF;

    IF NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'Customer company_id cannot be changed.' USING ERRCODE = '42501';
    END IF;

    IF NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'Customer created_by cannot be changed.' USING ERRCODE = '42501';
    END IF;

    IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'Customer created_at cannot be changed.' USING ERRCODE = '42501';
    END IF;

    IF NEW.is_active IS DISTINCT FROM OLD.is_active
       AND NOT public.is_company_admin(OLD.company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins may archive or restore customers.'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_customer_changes() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_guard_customer_changes ON public.customers;
CREATE TRIGGER trg_guard_customer_changes
    BEFORE UPDATE ON public.customers
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_customer_changes();

-- 5. Enable Row Level Security and define tenant & role policies
ALTER TABLE public.customers ENABLE ROW LEVEL SECURITY;

-- All active company members (owner, admin, estimator, viewer) can view their company's customers
DROP POLICY IF EXISTS customers_select_member ON public.customers;
CREATE POLICY customers_select_member
    ON public.customers
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

-- Only owner, admin, and estimator can create customers; estimators cannot create pre-archived rows
DROP POLICY IF EXISTS customers_insert_editor ON public.customers;
CREATE POLICY customers_insert_editor
    ON public.customers
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_customers(company_id)
        AND created_by = (SELECT auth.uid())
        AND (is_active = true OR public.is_company_admin(company_id))
    );

-- Only owner, admin, and estimator can update customers (archive/restore restricted further by guard trigger)
DROP POLICY IF EXISTS customers_update_editor ON public.customers;
CREATE POLICY customers_update_editor
    ON public.customers
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_customers(company_id))
    WITH CHECK (public.can_edit_company_customers(company_id));

COMMIT;
