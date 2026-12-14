-- WireQuote Phase 3, Milestone 3.3: Multi-Tenant Labour & Service Catalogue
-- Run this migration via the Supabase Dashboard SQL Editor after 0005_materials_catalogue.sql.
-- Reuses shared public.material_units for consistent measurement units across materials and services.

-- =============================================================================
-- 1. Service Categories (Company-Scoped)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.service_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 80),
    description text CHECK (description IS NULL OR char_length(description) <= 400),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_service_categories_company_id UNIQUE (company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_service_categories_company_lower_name
    ON public.service_categories (company_id, lower(btrim(name)));

CREATE INDEX IF NOT EXISTS idx_service_categories_company_active
    ON public.service_categories (company_id, is_active, name);

DROP TRIGGER IF EXISTS trg_service_categories_updated_at ON public.service_categories;
CREATE TRIGGER trg_service_categories_updated_at
    BEFORE UPDATE ON public.service_categories
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 2. Labour & Services Catalogue (Same-Company Composite FKs, DB Duplicate Guards)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.services (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    category_id uuid,
    unit_id uuid,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 2 AND 160),
    service_code text CHECK (
        service_code IS NULL
        OR char_length(btrim(service_code)) BETWEEN 1 AND 64
    ),
    description text CHECK (description IS NULL OR char_length(description) <= 2000),
    selling_price numeric(12, 2) NOT NULL DEFAULT 0.00 CHECK (selling_price >= 0),
    gst_rate numeric(5, 2) NOT NULL DEFAULT 18.00 CHECK (gst_rate >= 0 AND gst_rate <= 100),
    sac_code text CHECK (sac_code IS NULL OR char_length(sac_code) <= 20),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_services_company_id UNIQUE (company_id, id),
    CONSTRAINT fk_services_company_category
        FOREIGN KEY (company_id, category_id)
        REFERENCES public.service_categories(company_id, id),
    CONSTRAINT fk_services_company_unit
        FOREIGN KEY (company_id, unit_id)
        REFERENCES public.material_units(company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_services_company_lower_code
    ON public.services (company_id, lower(btrim(service_code)))
    WHERE service_code IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_services_company_lower_name
    ON public.services (company_id, lower(btrim(name)));

CREATE INDEX IF NOT EXISTS idx_services_company_active_name
    ON public.services (company_id, is_active, name);

CREATE INDEX IF NOT EXISTS idx_services_company_category
    ON public.services (company_id, category_id);

CREATE INDEX IF NOT EXISTS idx_services_company_unit
    ON public.services (company_id, unit_id);

CREATE INDEX IF NOT EXISTS idx_services_company_created_at
    ON public.services (company_id, created_at DESC, id);

DROP TRIGGER IF EXISTS trg_services_updated_at ON public.services;
CREATE TRIGGER trg_services_updated_at
    BEFORE UPDATE ON public.services
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 3. Protected Internal Service Costs (Owner & Admin Only at PostgreSQL RLS Level)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.service_costs (
    service_id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    cost_price numeric(12, 2) CHECK (cost_price IS NULL OR cost_price >= 0),
    updated_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_service_costs_company_service
        FOREIGN KEY (company_id, service_id)
        REFERENCES public.services(company_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_service_costs_company
    ON public.service_costs (company_id);

DROP TRIGGER IF EXISTS trg_service_costs_updated_at ON public.service_costs;
CREATE TRIGGER trg_service_costs_updated_at
    BEFORE UPDATE ON public.service_costs
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 4. Explicit Table Grants (No Permanent DELETE Grant on Catalogue Tables)
-- =============================================================================
REVOKE ALL ON TABLE
    public.service_categories,
    public.services,
    public.service_costs
FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.service_categories,
    public.services,
    public.service_costs
TO authenticated;

-- =============================================================================
-- 5. Helper Functions & Immutability / Archive Guards
-- =============================================================================
CREATE OR REPLACE FUNCTION public.can_edit_company_services(p_company_id uuid)
RETURNS boolean
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.company_members AS cm
        WHERE cm.company_id = p_company_id
          AND cm.user_id = auth.uid()
          AND cm.is_active = true
          AND cm.role IN ('owner', 'admin', 'estimator')
    );
$$;

REVOKE ALL ON FUNCTION public.can_edit_company_services(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.can_edit_company_services(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.guard_service_metadata_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.id IS DISTINCT FROM OLD.id THEN
        RAISE EXCEPTION 'id cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'company_id cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.created_by IS DISTINCT FROM OLD.created_by THEN
        RAISE EXCEPTION 'created_by cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'created_at cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.is_active IS DISTINCT FROM OLD.is_active
       AND NOT public.is_company_admin(OLD.company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins can archive or restore service catalogue metadata.'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_service_metadata_changes() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.guard_service_metadata_changes() TO authenticated;

DROP TRIGGER IF EXISTS trg_guard_service_categories_changes ON public.service_categories;
CREATE TRIGGER trg_guard_service_categories_changes
    BEFORE UPDATE ON public.service_categories
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_service_metadata_changes();

DROP TRIGGER IF EXISTS trg_guard_services_changes ON public.services;
CREATE TRIGGER trg_guard_services_changes
    BEFORE UPDATE ON public.services
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_service_metadata_changes();

CREATE OR REPLACE FUNCTION public.guard_service_cost_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.service_id IS DISTINCT FROM OLD.service_id THEN
        RAISE EXCEPTION 'service_id cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.company_id IS DISTINCT FROM OLD.company_id THEN
        RAISE EXCEPTION 'company_id cannot be changed' USING ERRCODE = '42501';
    END IF;

    IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'created_at cannot be changed' USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_service_cost_changes() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.guard_service_cost_changes() TO authenticated;

DROP TRIGGER IF EXISTS trg_guard_service_costs_changes ON public.service_costs;
CREATE TRIGGER trg_guard_service_costs_changes
    BEFORE UPDATE ON public.service_costs
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_service_cost_changes();

-- =============================================================================
-- 6. Starter Service Categories & Shared Units + Cross-Process Transactional Import
-- =============================================================================
CREATE OR REPLACE FUNCTION public.seed_default_service_catalog_metadata(p_company_id uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_cat_count integer := 0;
    v_unit_count integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.can_edit_company_services(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to initialize service catalogue metadata.'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.service_categories (company_id, name, description, created_by)
    VALUES
        (p_company_id, 'Point Wiring & Cabling', 'Point wiring, sub-main pulls, and cable termination labour', v_user_id),
        (p_company_id, 'Switchgear & DB Installation', 'Distribution board mounting, dressing, and MCB/RCCB installation', v_user_id),
        (p_company_id, 'Conduit & Tray Work', 'Concealed/surface conduit chasing and cable tray erection', v_user_id),
        (p_company_id, 'Lighting & Fixture Installation', 'Luminaire mounting, ceiling fans, and high-bay fixing', v_user_id),
        (p_company_id, 'Earthing & Lightning Protection', 'Earth pit excavation, strip laying, and arrester installation', v_user_id),
        (p_company_id, 'Testing & Commissioning', 'Megger testing, load balancing, and commissioning checks', v_user_id),
        (p_company_id, 'Maintenance & Troubleshooting', 'Fault finding, AMC visits, and corrective repairs', v_user_id)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cat_count = ROW_COUNT;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES
        (p_company_id, 'Point', 'pt', v_user_id),
        (p_company_id, 'Hour', 'hr', v_user_id),
        (p_company_id, 'Day', 'day', v_user_id),
        (p_company_id, 'Job', 'job', v_user_id),
        (p_company_id, 'Meter', 'm', v_user_id),
        (p_company_id, 'Piece', 'pcs', v_user_id),
        (p_company_id, 'Set', 'set', v_user_id)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_unit_count = ROW_COUNT;

    RETURN jsonb_build_object(
        'categories_added', v_cat_count,
        'units_added', v_unit_count
    );
END;
$$;

REVOKE ALL ON FUNCTION public.seed_default_service_catalog_metadata(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.seed_default_service_catalog_metadata(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.import_services_batch(
    p_company_id uuid,
    p_rows jsonb,
    p_skip_duplicates boolean DEFAULT false
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_row jsonb;
    v_service_id uuid;
    v_cat_id uuid;
    v_unit_id uuid;
    v_name text;
    v_service_code text;
    v_cost_price numeric(12, 2);
    v_inserted integer := 0;
    v_skipped integer := 0;
    v_is_dup boolean;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins can bulk import services.'
            USING ERRCODE = '42501';
    END IF;

    IF p_rows IS NULL OR jsonb_typeof(p_rows) <> 'array' THEN
        RAISE EXCEPTION 'p_rows must be a JSON array.' USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_rows) = 0 OR jsonb_array_length(p_rows) > 500 THEN
        RAISE EXCEPTION 'Import batch must contain between 1 and 500 rows.'
            USING ERRCODE = '22023';
    END IF;

    -- Serialize concurrent imports per company at PostgreSQL level across all workers/processes
    PERFORM pg_advisory_xact_lock(hashtextextended('import_services:' || p_company_id::text, 0));

    FOR v_row IN SELECT value FROM jsonb_array_elements(p_rows) AS t(value)
    LOOP
        v_cat_id := NULLIF(btrim(COALESCE(v_row->>'category_id', '')), '')::uuid;
        v_unit_id := NULLIF(btrim(COALESCE(v_row->>'unit_id', '')), '')::uuid;
        v_name := btrim(COALESCE(v_row->>'name', ''));
        v_service_code := NULLIF(btrim(COALESCE(v_row->>'service_code', '')), '');

        SELECT EXISTS (
            SELECT 1
            FROM public.services AS s
            WHERE s.company_id = p_company_id
              AND (
                  (
                      v_service_code IS NOT NULL
                      AND s.service_code IS NOT NULL
                      AND lower(btrim(s.service_code)) = lower(btrim(v_service_code))
                  )
                  OR lower(btrim(s.name)) = lower(btrim(v_name))
              )
        ) INTO v_is_dup;

        IF v_is_dup THEN
            IF NOT COALESCE(p_skip_duplicates, false) THEN
                RAISE EXCEPTION 'Service import conflicts with existing catalogue item (%). Existing rates will not be overwritten.', v_name
                    USING ERRCODE = '23505';
            END IF;
            v_skipped := v_skipped + 1;
            CONTINUE;
        END IF;

        INSERT INTO public.services (
            company_id,
            category_id,
            unit_id,
            name,
            service_code,
            description,
            selling_price,
            gst_rate,
            sac_code,
            is_active,
            created_by
        )
        VALUES (
            p_company_id,
            v_cat_id,
            v_unit_id,
            v_name,
            v_service_code,
            NULLIF(btrim(COALESCE(v_row->>'description', '')), ''),
            COALESCE(NULLIF(v_row->>'selling_price', '')::numeric(12, 2), 0.00),
            COALESCE(NULLIF(v_row->>'gst_rate', '')::numeric(5, 2), 18.00),
            NULLIF(btrim(COALESCE(v_row->>'sac_code', '')), ''),
            true,
            v_user_id
        )
        RETURNING id INTO v_service_id;

        IF (v_row ? 'cost_price') AND NULLIF(btrim(COALESCE(v_row->>'cost_price', '')), '') IS NOT NULL THEN
            v_cost_price := (v_row->>'cost_price')::numeric(12, 2);
            INSERT INTO public.service_costs (
                service_id,
                company_id,
                cost_price,
                updated_by
            )
            VALUES (
                v_service_id,
                p_company_id,
                v_cost_price,
                v_user_id
            );
        END IF;

        v_inserted := v_inserted + 1;
    END LOOP;

    RETURN jsonb_build_object(
        'inserted_count', v_inserted,
        'skipped_duplicate_count', v_skipped
    );
END;
$$;

REVOKE ALL ON FUNCTION public.import_services_batch(uuid, jsonb, boolean) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.import_services_batch(uuid, jsonb, boolean) TO authenticated;

-- =============================================================================
-- 7. Row Level Security Policies
-- =============================================================================
ALTER TABLE public.service_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.services ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.service_costs ENABLE ROW LEVEL SECURITY;

-- service_categories
DROP POLICY IF EXISTS "Members can view company service categories" ON public.service_categories;
CREATE POLICY "Members can view company service categories"
    ON public.service_categories
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS "Editors can create company service categories" ON public.service_categories;
CREATE POLICY "Editors can create company service categories"
    ON public.service_categories
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_services(company_id)
        AND created_by = auth.uid()
        AND is_active = true
    );

DROP POLICY IF EXISTS "Editors can update company service categories" ON public.service_categories;
CREATE POLICY "Editors can update company service categories"
    ON public.service_categories
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_services(company_id))
    WITH CHECK (public.can_edit_company_services(company_id));

-- services (Viewable by members, editable by owner/admin/estimator, NO cost column)
DROP POLICY IF EXISTS "Members can view company services" ON public.services;
CREATE POLICY "Members can view company services"
    ON public.services
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS "Editors can create company services" ON public.services;
CREATE POLICY "Editors can create company services"
    ON public.services
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_services(company_id)
        AND created_by = auth.uid()
        AND is_active = true
    );

DROP POLICY IF EXISTS "Editors can update company services" ON public.services;
CREATE POLICY "Editors can update company services"
    ON public.services
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_services(company_id))
    WITH CHECK (public.can_edit_company_services(company_id));

-- service_costs (Strictly Owner & Admin ONLY)
DROP POLICY IF EXISTS "Admins can view service internal costs" ON public.service_costs;
CREATE POLICY "Admins can view service internal costs"
    ON public.service_costs
    FOR SELECT
    TO authenticated
    USING (public.is_company_admin(company_id));

DROP POLICY IF EXISTS "Admins can create service internal costs" ON public.service_costs;
CREATE POLICY "Admins can create service internal costs"
    ON public.service_costs
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.is_company_admin(company_id)
        AND updated_by = auth.uid()
    );

DROP POLICY IF EXISTS "Admins can update service internal costs" ON public.service_costs;
CREATE POLICY "Admins can update service internal costs"
    ON public.service_costs
    FOR UPDATE
    TO authenticated
    USING (public.is_company_admin(company_id))
    WITH CHECK (
        public.is_company_admin(company_id)
        AND updated_by = auth.uid()
    );
