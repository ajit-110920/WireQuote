-- WireQuote Phase 3 Additive Hardening: Migration 0007 — Materials Duplicate Protection
-- Run AFTER 0006_services_catalogue.sql and AFTER reviewing audit_materials_duplicates_pre_0007.sql.
-- Does NOT modify previously applied 0005_materials_catalogue.sql.
--
-- Material Identity Business Rules:
--   1. Coded items (material_code IS NOT NULL): uniquely identified per company by
--      normalized material_code (enforced by existing uq_materials_company_lower_code).
--      Distinct SKUs sharing a name/brand/model/specs are allowed as valid SKU variants.
--   2. Uncoded items (material_code IS NULL): uniquely identified per company by normalized
--      (name, brand, model_number, specifications). Variants differing by brand, model_number,
--      or specifications remain allowed so legitimate catalogue variants are never blocked.

-- =============================================================================
-- 1. Database-Level Uncoded Identity Uniqueness + Lookup Index
-- =============================================================================
CREATE UNIQUE INDEX IF NOT EXISTS uq_materials_company_identity
    ON public.materials (
        company_id,
        lower(btrim(name)),
        lower(btrim(coalesce(brand, ''))),
        lower(btrim(coalesce(model_number, ''))),
        md5(lower(btrim(coalesce(specifications, ''))))
    )
    WHERE material_code IS NULL;

CREATE INDEX IF NOT EXISTS idx_materials_company_identity_lookup
    ON public.materials (
        company_id,
        lower(btrim(name)),
        lower(btrim(coalesce(brand, ''))),
        lower(btrim(coalesce(model_number, ''))),
        md5(lower(btrim(coalesce(specifications, ''))))
    );

-- =============================================================================
-- 2. Cross-Process Transactional Bulk Import RPC (Advisory Lock + Duplicate Protection)
-- =============================================================================
DROP FUNCTION IF EXISTS public.import_materials_batch(uuid, jsonb);

CREATE OR REPLACE FUNCTION public.import_materials_batch(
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
    v_material_id uuid;
    v_cat_id uuid;
    v_unit_id uuid;
    v_name text;
    v_material_code text;
    v_brand text;
    v_model_number text;
    v_specifications text;
    v_purchase_price numeric(12, 2);
    v_inserted integer := 0;
    v_skipped integer := 0;
    v_is_dup boolean;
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

    -- Serialize concurrent material imports per company across all backend processes/workers
    PERFORM pg_catalog.pg_advisory_xact_lock(
        pg_catalog.hashtextextended('import_materials:' || p_company_id::text, 0)
    );

    FOR v_row IN SELECT value FROM jsonb_array_elements(p_rows) AS t(value)
    LOOP
        v_cat_id := NULLIF(btrim(COALESCE(v_row->>'category_id', '')), '')::uuid;
        v_unit_id := NULLIF(btrim(COALESCE(v_row->>'unit_id', '')), '')::uuid;
        v_name := btrim(COALESCE(v_row->>'name', ''));
        v_material_code := NULLIF(btrim(COALESCE(v_row->>'material_code', '')), '');
        v_brand := NULLIF(btrim(COALESCE(v_row->>'brand', '')), '');
        v_model_number := NULLIF(btrim(COALESCE(v_row->>'model_number', '')), '');
        v_specifications := NULLIF(btrim(COALESCE(v_row->>'specifications', '')), '');

        IF v_material_code IS NOT NULL THEN
            SELECT EXISTS (
                SELECT 1
                FROM public.materials AS m
                WHERE m.company_id = p_company_id
                  AND m.material_code IS NOT NULL
                  AND lower(btrim(m.material_code)) = lower(btrim(v_material_code))
            ) INTO v_is_dup;
        ELSE
            SELECT EXISTS (
                SELECT 1
                FROM public.materials AS m
                WHERE m.company_id = p_company_id
                  AND m.material_code IS NULL
                  AND lower(btrim(m.name)) = lower(btrim(v_name))
                  AND lower(btrim(COALESCE(m.brand, ''))) = lower(btrim(COALESCE(v_brand, '')))
                  AND lower(btrim(COALESCE(m.model_number, ''))) = lower(btrim(COALESCE(v_model_number, '')))
                  AND md5(lower(btrim(COALESCE(m.specifications, '')))) = md5(lower(btrim(COALESCE(v_specifications, ''))))
            ) INTO v_is_dup;
        END IF;

        IF v_is_dup THEN
            IF NOT COALESCE(p_skip_duplicates, false) THEN
                RAISE EXCEPTION 'Material import conflicts with existing catalogue item (%). Existing prices will not be overwritten.', v_name
                    USING ERRCODE = '23505';
            END IF;
            v_skipped := v_skipped + 1;
            CONTINUE;
        END IF;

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
            v_name,
            v_material_code,
            v_brand,
            v_model_number,
            v_specifications,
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

    RETURN jsonb_build_object(
        'inserted_count', v_inserted,
        'skipped_duplicate_count', v_skipped
    );
END;
$$;

REVOKE ALL ON FUNCTION public.import_materials_batch(uuid, jsonb, boolean) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.import_materials_batch(uuid, jsonb, boolean) TO authenticated;
