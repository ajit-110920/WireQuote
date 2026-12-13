-- WireQuote Phase 3, Milestone 3.2: Multi-Tenant Products & Materials Catalogue
-- Run this migration via the Supabase Dashboard SQL Editor after 0004_customers.sql.

-- =============================================================================
-- 1. Material Categories (Company-Scoped)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.material_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 80),
    description text CHECK (description IS NULL OR char_length(description) <= 400),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_material_categories_company_id UNIQUE (company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_material_categories_company_lower_name
    ON public.material_categories (company_id, lower(btrim(name)));

CREATE INDEX IF NOT EXISTS idx_material_categories_company_active
    ON public.material_categories (company_id, is_active, name);

DROP TRIGGER IF EXISTS trg_material_categories_updated_at ON public.material_categories;
CREATE TRIGGER trg_material_categories_updated_at
    BEFORE UPDATE ON public.material_categories
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 2. Material Units (Company-Scoped)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.material_units (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 50),
    symbol text NOT NULL CHECK (char_length(btrim(symbol)) BETWEEN 1 AND 20),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_material_units_company_id UNIQUE (company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_material_units_company_lower_name
    ON public.material_units (company_id, lower(btrim(name)));

CREATE UNIQUE INDEX IF NOT EXISTS uq_material_units_company_lower_symbol
    ON public.material_units (company_id, lower(btrim(symbol)));

CREATE INDEX IF NOT EXISTS idx_material_units_company_active
    ON public.material_units (company_id, is_active, name);

DROP TRIGGER IF EXISTS trg_material_units_updated_at ON public.material_units;
CREATE TRIGGER trg_material_units_updated_at
    BEFORE UPDATE ON public.material_units
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 3. Materials Catalogue (Same-Company Composite FKs, Decimal Prices, No Cost Column)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.materials (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    category_id uuid,
    unit_id uuid,
    name text NOT NULL CHECK (char_length(btrim(name)) BETWEEN 2 AND 160),
    material_code text CHECK (
        material_code IS NULL
        OR char_length(btrim(material_code)) BETWEEN 1 AND 64
    ),
    brand text CHECK (brand IS NULL OR char_length(brand) <= 100),
    model_number text CHECK (model_number IS NULL OR char_length(model_number) <= 100),
    specifications text CHECK (specifications IS NULL OR char_length(specifications) <= 1000),
    description text CHECK (description IS NULL OR char_length(description) <= 2000),
    selling_price numeric(12, 2) NOT NULL DEFAULT 0.00 CHECK (selling_price >= 0),
    gst_rate numeric(5, 2) NOT NULL DEFAULT 18.00 CHECK (gst_rate >= 0 AND gst_rate <= 100),
    hsn_code text CHECK (hsn_code IS NULL OR char_length(hsn_code) <= 20),
    is_active boolean NOT NULL DEFAULT true,
    created_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT uq_materials_company_id UNIQUE (company_id, id),
    CONSTRAINT fk_materials_company_category
        FOREIGN KEY (company_id, category_id)
        REFERENCES public.material_categories(company_id, id),
    CONSTRAINT fk_materials_company_unit
        FOREIGN KEY (company_id, unit_id)
        REFERENCES public.material_units(company_id, id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_materials_company_lower_code
    ON public.materials (company_id, lower(btrim(material_code)))
    WHERE material_code IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_materials_company_active_name
    ON public.materials (company_id, is_active, name);

CREATE INDEX IF NOT EXISTS idx_materials_company_category
    ON public.materials (company_id, category_id);

CREATE INDEX IF NOT EXISTS idx_materials_company_unit
    ON public.materials (company_id, unit_id);

CREATE INDEX IF NOT EXISTS idx_materials_company_brand
    ON public.materials (company_id, brand)
    WHERE brand IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_materials_company_created_at
    ON public.materials (company_id, created_at DESC, id);

DROP TRIGGER IF EXISTS trg_materials_updated_at ON public.materials;
CREATE TRIGGER trg_materials_updated_at
    BEFORE UPDATE ON public.materials
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 4. Protected Purchase Costs Table (Owner & Admin Only at PostgreSQL RLS Level)
-- =============================================================================
CREATE TABLE IF NOT EXISTS public.material_costs (
    material_id uuid PRIMARY KEY,
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    purchase_price numeric(12, 2) CHECK (purchase_price IS NULL OR purchase_price >= 0),
    updated_by uuid NOT NULL REFERENCES auth.users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT fk_material_costs_company_material
        FOREIGN KEY (company_id, material_id)
        REFERENCES public.materials(company_id, id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_material_costs_company
    ON public.material_costs (company_id);

DROP TRIGGER IF EXISTS trg_material_costs_updated_at ON public.material_costs;
CREATE TRIGGER trg_material_costs_updated_at
    BEFORE UPDATE ON public.material_costs
    FOR EACH ROW
    EXECUTE FUNCTION public.set_updated_at();

-- =============================================================================
-- 5. Explicit Table Grants (No Permanent DELETE Grant on Catalogue Tables)
-- =============================================================================
REVOKE ALL ON TABLE
    public.material_categories,
    public.material_units,
    public.materials,
    public.material_costs
FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT, UPDATE ON TABLE
    public.material_categories,
    public.material_units,
    public.materials,
    public.material_costs
TO authenticated;

-- =============================================================================
-- 6. Helper Functions & Immutability / Archive Guards
-- =============================================================================
CREATE OR REPLACE FUNCTION public.can_edit_company_materials(p_company_id uuid)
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

REVOKE ALL ON FUNCTION public.can_edit_company_materials(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.can_edit_company_materials(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.guard_material_metadata_changes()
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
        RAISE EXCEPTION 'Only company owners and admins can archive or restore catalogue metadata.'
            USING ERRCODE = '42501';
    END IF;

    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.guard_material_metadata_changes() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.guard_material_metadata_changes() TO authenticated;

DROP TRIGGER IF EXISTS trg_guard_material_categories_changes ON public.material_categories;
CREATE TRIGGER trg_guard_material_categories_changes
    BEFORE UPDATE ON public.material_categories
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_material_metadata_changes();

DROP TRIGGER IF EXISTS trg_guard_material_units_changes ON public.material_units;
CREATE TRIGGER trg_guard_material_units_changes
    BEFORE UPDATE ON public.material_units
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_material_metadata_changes();

DROP TRIGGER IF EXISTS trg_guard_materials_changes ON public.materials;
CREATE TRIGGER trg_guard_materials_changes
    BEFORE UPDATE ON public.materials
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_material_metadata_changes();

CREATE OR REPLACE FUNCTION public.guard_material_cost_changes()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
BEGIN
    IF NEW.material_id IS DISTINCT FROM OLD.material_id THEN
        RAISE EXCEPTION 'material_id cannot be changed' USING ERRCODE = '42501';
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

REVOKE ALL ON FUNCTION public.guard_material_cost_changes() FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.guard_material_cost_changes() TO authenticated;

DROP TRIGGER IF EXISTS trg_guard_material_costs_changes ON public.material_costs;
CREATE TRIGGER trg_guard_material_costs_changes
    BEFORE UPDATE ON public.material_costs
    FOR EACH ROW
    EXECUTE FUNCTION public.guard_material_cost_changes();

-- =============================================================================
-- 7. Optional Starter Categories & Units + Transactional Bulk Import RPCs
-- =============================================================================
CREATE OR REPLACE FUNCTION public.seed_default_material_catalog_metadata(p_company_id uuid)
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

    IF NOT public.can_edit_company_materials(p_company_id) THEN
        RAISE EXCEPTION 'Insufficient permissions to initialize catalogue metadata.'
            USING ERRCODE = '42501';
    END IF;

    INSERT INTO public.material_categories (company_id, name, description, created_by)
    VALUES
        (p_company_id, 'Cables & Wires', 'Power cables, flexible copper wires, and control cabling', v_user_id),
        (p_company_id, 'Switchgear & MCBs', 'MCBs, RCCBs, isolators, MCCBs, and surge protectors', v_user_id),
        (p_company_id, 'Conduits & Raceways', 'PVC/GI conduits, cable trays, trunking, and bends', v_user_id),
        (p_company_id, 'Switches & Sockets', 'Modular switches, power sockets, plates, and boxes', v_user_id),
        (p_company_id, 'Lighting & Fixtures', 'LED luminaires, battens, high-bays, and drivers', v_user_id),
        (p_company_id, 'Panels & Distribution Boards', 'DB enclosures, busbars, and panel assemblies', v_user_id),
        (p_company_id, 'Earthing & Protection', 'Earthing electrodes, GI strips, and lightning arresters', v_user_id),
        (p_company_id, 'Accessories & Consumables', 'Lugs, glands, ferrules, ties, and insulation tapes', v_user_id)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_cat_count = ROW_COUNT;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES
        (p_company_id, 'Piece', 'pcs', v_user_id),
        (p_company_id, 'Meter', 'm', v_user_id),
        (p_company_id, 'Foot', 'ft', v_user_id),
        (p_company_id, 'Roll', 'roll', v_user_id),
        (p_company_id, 'Box', 'box', v_user_id),
        (p_company_id, 'Set', 'set', v_user_id),
        (p_company_id, 'Kilogram', 'kg', v_user_id),
        (p_company_id, 'Number', 'nos', v_user_id)
    ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS v_unit_count = ROW_COUNT;

    RETURN jsonb_build_object(
        'categories_added', v_cat_count,
        'units_added', v_unit_count
    );
END;
$$;

REVOKE ALL ON FUNCTION public.seed_default_material_catalog_metadata(uuid) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.seed_default_material_catalog_metadata(uuid) TO authenticated;

CREATE OR REPLACE FUNCTION public.import_materials_batch(
    p_company_id uuid,
    p_rows jsonb
)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    v_user_id uuid := auth.uid();
    v_row jsonb;
    v_material_id uuid;
    v_cat_id uuid;
    v_unit_id uuid;
    v_purchase_price numeric(12, 2);
    v_inserted integer := 0;
BEGIN
    IF v_user_id IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    IF NOT public.is_company_admin(p_company_id) THEN
        RAISE EXCEPTION 'Only company owners and admins can bulk import materials.'
            USING ERRCODE = '42501';
    END IF;

    IF p_rows IS NULL OR jsonb_typeof(p_rows) <> 'array' THEN
        RAISE EXCEPTION 'p_rows must be a JSON array.' USING ERRCODE = '22023';
    END IF;

    IF jsonb_array_length(p_rows) = 0 OR jsonb_array_length(p_rows) > 500 THEN
        RAISE EXCEPTION 'Import batch must contain between 1 and 500 rows.'
            USING ERRCODE = '22023';
    END IF;

    FOR v_row IN SELECT value FROM jsonb_array_elements(p_rows) AS t(value)
    LOOP
        v_cat_id := NULLIF(btrim(COALESCE(v_row->>'category_id', '')), '')::uuid;
        v_unit_id := NULLIF(btrim(COALESCE(v_row->>'unit_id', '')), '')::uuid;

        INSERT INTO public.materials (
            company_id,
            category_id,
            unit_id,
            name,
            material_code,
            brand,
            model_number,
            specifications,
            description,
            selling_price,
            gst_rate,
            hsn_code,
            is_active,
            created_by
        )
        VALUES (
            p_company_id,
            v_cat_id,
            v_unit_id,
            btrim(v_row->>'name'),
            NULLIF(btrim(COALESCE(v_row->>'material_code', '')), ''),
            NULLIF(btrim(COALESCE(v_row->>'brand', '')), ''),
            NULLIF(btrim(COALESCE(v_row->>'model_number', '')), ''),
            NULLIF(btrim(COALESCE(v_row->>'specifications', '')), ''),
            NULLIF(btrim(COALESCE(v_row->>'description', '')), ''),
            COALESCE(NULLIF(v_row->>'selling_price', '')::numeric(12, 2), 0.00),
            COALESCE(NULLIF(v_row->>'gst_rate', '')::numeric(5, 2), 18.00),
            NULLIF(btrim(COALESCE(v_row->>'hsn_code', '')), ''),
            true,
            v_user_id
        )
        RETURNING id INTO v_material_id;

        IF (v_row ? 'purchase_price') AND NULLIF(btrim(COALESCE(v_row->>'purchase_price', '')), '') IS NOT NULL THEN
            v_purchase_price := (v_row->>'purchase_price')::numeric(12, 2);
            INSERT INTO public.material_costs (
                material_id,
                company_id,
                purchase_price,
                updated_by
            )
            VALUES (
                v_material_id,
                p_company_id,
                v_purchase_price,
                v_user_id
            );
        END IF;

        v_inserted := v_inserted + 1;
    END LOOP;

    RETURN jsonb_build_object('inserted_count', v_inserted);
END;
$$;

REVOKE ALL ON FUNCTION public.import_materials_batch(uuid, jsonb) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.import_materials_batch(uuid, jsonb) TO authenticated;

-- =============================================================================
-- 8. Row Level Security Policies
-- =============================================================================
ALTER TABLE public.material_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.material_units ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.materials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.material_costs ENABLE ROW LEVEL SECURITY;

-- material_categories
DROP POLICY IF EXISTS "Members can view company material categories" ON public.material_categories;
CREATE POLICY "Members can view company material categories"
    ON public.material_categories
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS "Editors can create company material categories" ON public.material_categories;
CREATE POLICY "Editors can create company material categories"
    ON public.material_categories
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_materials(company_id)
        AND created_by = auth.uid()
        AND is_active = true
    );

DROP POLICY IF EXISTS "Editors can update company material categories" ON public.material_categories;
CREATE POLICY "Editors can update company material categories"
    ON public.material_categories
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_materials(company_id))
    WITH CHECK (public.can_edit_company_materials(company_id));

-- material_units
DROP POLICY IF EXISTS "Members can view company material units" ON public.material_units;
CREATE POLICY "Members can view company material units"
    ON public.material_units
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS "Editors can create company material units" ON public.material_units;
CREATE POLICY "Editors can create company material units"
    ON public.material_units
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_materials(company_id)
        AND created_by = auth.uid()
        AND is_active = true
    );

DROP POLICY IF EXISTS "Editors can update company material units" ON public.material_units;
CREATE POLICY "Editors can update company material units"
    ON public.material_units
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_materials(company_id))
    WITH CHECK (public.can_edit_company_materials(company_id));

-- materials
DROP POLICY IF EXISTS "Members can view company materials" ON public.materials;
CREATE POLICY "Members can view company materials"
    ON public.materials
    FOR SELECT
    TO authenticated
    USING (public.is_company_member(company_id));

DROP POLICY IF EXISTS "Editors can create company materials" ON public.materials;
CREATE POLICY "Editors can create company materials"
    ON public.materials
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.can_edit_company_materials(company_id)
        AND created_by = auth.uid()
        AND is_active = true
    );

DROP POLICY IF EXISTS "Editors can update company materials" ON public.materials;
CREATE POLICY "Editors can update company materials"
    ON public.materials
    FOR UPDATE
    TO authenticated
    USING (public.can_edit_company_materials(company_id))
    WITH CHECK (public.can_edit_company_materials(company_id));

-- material_costs (Strictly Owner & Admin ONLY)
DROP POLICY IF EXISTS "Admins can view material purchase costs" ON public.material_costs;
CREATE POLICY "Admins can view material purchase costs"
    ON public.material_costs
    FOR SELECT
    TO authenticated
    USING (public.is_company_admin(company_id));

DROP POLICY IF EXISTS "Admins can create material purchase costs" ON public.material_costs;
CREATE POLICY "Admins can create material purchase costs"
    ON public.material_costs
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.is_company_admin(company_id)
        AND updated_by = auth.uid()
    );

DROP POLICY IF EXISTS "Admins can update material purchase costs" ON public.material_costs;
CREATE POLICY "Admins can update material purchase costs"
    ON public.material_costs
    FOR UPDATE
    TO authenticated
    USING (public.is_company_admin(company_id))
    WITH CHECK (
        public.is_company_admin(company_id)
        AND updated_by = auth.uid()
    );
