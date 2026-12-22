-- WireQuote Phase 4, Milestone 4.3 — Verification Script for 0022_catalogue_matching.sql
-- Execute Part A (read-only) then Part B (transactional ROLLBACK) in Supabase Dashboard SQL Editor or PG16.

-- =============================================================================
-- PART A — READ-ONLY SCHEMA, GRANTS, RLS, TRIGGERS & HNSW INDEX VERIFICATION
-- =============================================================================
SELECT
    c.relname AS table_name,
    c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'catalogue_item_embeddings';

SELECT
    grantee,
    privilege_type
FROM information_schema.table_privileges
WHERE table_schema = 'public'
  AND table_name = 'catalogue_item_embeddings'
ORDER BY grantee, privilege_type;

SELECT
    policyname,
    cmd
FROM pg_policies
WHERE schemaname = 'public'
  AND tablename = 'catalogue_item_embeddings';

SELECT
    indexname,
    indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'catalogue_item_embeddings'
ORDER BY indexname;

SELECT
    t.tgname AS trigger_name,
    cls.relname AS table_name
FROM pg_trigger t
JOIN pg_class cls ON cls.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = cls.relnamespace
WHERE n.nspname = 'public'
  AND NOT t.tgisinternal
  AND t.tgname IN (
      'trg_catalogue_item_embeddings_updated_at',
      'trg_materials_invalidate_catalogue_embeddings',
      'trg_services_invalidate_catalogue_embeddings',
      'trg_material_categories_invalidate_embeddings',
      'trg_service_categories_invalidate_embeddings',
      'trg_material_units_invalidate_embeddings'
  )
ORDER BY cls.relname, t.tgname;

SELECT
    p.proname AS function_name,
    p.prosecdef AS is_security_definer,
    p.proconfig AS function_config
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE (n.nspname = 'public' AND p.proname IN ('upsert_catalogue_item_embeddings', 'search_catalogue_item_embeddings'))
   OR (n.nspname = 'private' AND p.proname LIKE '_trg_invalidate_%')
ORDER BY n.nspname, p.proname;

-- =============================================================================
-- PART B — TRANSACTIONAL FUNCTIONAL & SECURITY TESTS (ALWAYS ROLLBACK)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_owner_a uuid := '31111111-1111-4111-8111-111111111111';
    v_est_a uuid := '32222222-2222-4222-8222-222222222222';
    v_viewer_a uuid := '33333333-3333-4333-8333-333333333333';
    v_owner_b uuid := '34444444-4444-4444-8444-444444444444';
    v_company_a public.companies;
    v_company_b public.companies;
    v_comp_a uuid;
    v_comp_b uuid;
    v_cat_a uuid;
    v_unit_a uuid;
    v_mat_a1 uuid;
    v_mat_a2 uuid;
    v_srv_a1 uuid;
    v_mat_b1 uuid;
    v_vec_cable text;
    v_vec_labour text;
    v_upserted integer;
    v_hits jsonb;
    v_rem integer;
BEGIN
    INSERT INTO auth.users (id, email)
    VALUES
        (v_owner_a, 'm43-owner-a@verify.local'),
        (v_est_a, 'm43-est-a@verify.local'),
        (v_viewer_a, 'm43-view-a@verify.local'),
        (v_owner_b, 'm43-owner-b@verify.local')
    ON CONFLICT (id) DO NOTHING;

    PERFORM set_config('request.jwt.claim.sub', v_owner_a::text, true);
    PERFORM set_config('request.jwt.claim.role', 'authenticated', true);
    v_company_a := public.create_company_with_owner('M43 Verify Co A');
    v_comp_a := v_company_a.id;

    INSERT INTO public.company_members (company_id, user_id, role, is_active)
    VALUES
        (v_comp_a, v_est_a, 'estimator', true),
        (v_comp_a, v_viewer_a, 'viewer', true);

    INSERT INTO public.material_categories (company_id, name, created_by)
    VALUES (v_comp_a, 'Cables', v_owner_a)
    RETURNING id INTO v_cat_a;

    INSERT INTO public.material_units (company_id, name, symbol, created_by)
    VALUES (v_comp_a, 'Meter', 'Mtr', v_owner_a)
    RETURNING id INTO v_unit_a;

    INSERT INTO public.materials (company_id, category_id, unit_id, name, material_code, specifications, selling_price, gst_rate, created_by)
    VALUES
        (v_comp_a, v_cat_a, v_unit_a, '4 Core 16 sq mm XLPE Armoured Cable', 'CBL-4C16', '4C 16 sq mm Copper', 450.00, 18.00, v_owner_a)
    RETURNING id INTO v_mat_a1;

    INSERT INTO public.materials (company_id, category_id, unit_id, name, material_code, specifications, selling_price, gst_rate, created_by)
    VALUES
        (v_comp_a, v_cat_a, v_unit_a, '4 Core 25 sq mm XLPE Armoured Cable', 'CBL-4C25', '4C 25 sq mm Copper', 620.00, 18.00, v_owner_a)
    RETURNING id INTO v_mat_a2;

    INSERT INTO public.services (company_id, unit_id, name, service_code, description, selling_price, gst_rate, created_by)
    VALUES
        (v_comp_a, v_unit_a, 'Cable Laying & Termination Labour', 'SRV-CBL', 'Trench laying & glanding', 125.00, 18.00, v_owner_a)
    RETURNING id INTO v_srv_a1;

    PERFORM set_config('request.jwt.claim.sub', v_owner_b::text, true);
    v_company_b := public.create_company_with_owner('M43 Verify Co B');
    v_comp_b := v_company_b.id;
    INSERT INTO public.materials (company_id, name, material_code, selling_price, gst_rate, created_by)
    VALUES (v_comp_b, 'Tenant B Secret Material', 'TB-001', 999.00, 18.00, v_owner_b)
    RETURNING id INTO v_mat_b1;

    -- Build deterministic unit L2-normalized 1536 vectors (dim 1 = 1.0 for cable, dim 2 = 1.0 for labour)
    SELECT '[' || string_agg(CASE WHEN i = 1 THEN '1.0' ELSE '0.0' END, ',') || ']'
    INTO v_vec_cable
    FROM generate_series(1, 1536) AS i;

    SELECT '[' || string_agg(CASE WHEN i = 2 THEN '1.0' ELSE '0.0' END, ',') || ']'
    INTO v_vec_labour
    FROM generate_series(1, 1536) AS i;

    -- 1. Viewer CANNOT mutate catalogue embeddings
    PERFORM set_config('request.jwt.claim.sub', v_viewer_a::text, true);
    BEGIN
        PERFORM public.upsert_catalogue_item_embeddings(
            v_comp_a,
            jsonb_build_array(jsonb_build_object(
                'item_type', 'material',
                'item_id', v_mat_a1,
                'content_sha256', repeat('a', 64),
                'embedding_text', v_vec_cable
            ))
        );
        RAISE EXCEPTION 'Viewer unexpectedly permitted to upsert catalogue embeddings!';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 2. Estimator CANNOT index Tenant B item inside Tenant A or Tenant B workspace
    PERFORM set_config('request.jwt.claim.sub', v_est_a::text, true);
    BEGIN
        PERFORM public.upsert_catalogue_item_embeddings(
            v_comp_a,
            jsonb_build_array(jsonb_build_object(
                'item_type', 'material',
                'item_id', v_mat_b1,
                'content_sha256', repeat('b', 64),
                'embedding_text', v_vec_cable
            ))
        );
        RAISE EXCEPTION 'Cross-tenant item indexing unexpectedly succeeded!';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 3. Estimator CAN batch upsert valid Company A materials + services
    v_upserted := public.upsert_catalogue_item_embeddings(
        v_comp_a,
        jsonb_build_array(
            jsonb_build_object(
                'item_type', 'material',
                'item_id', v_mat_a1,
                'content_sha256', repeat('1', 64),
                'embedding_text', v_vec_cable
            ),
            jsonb_build_object(
                'item_type', 'service',
                'item_id', v_srv_a1,
                'content_sha256', repeat('2', 64),
                'embedding_text', v_vec_labour
            )
        )
    );
    IF v_upserted <> 2 THEN
        RAISE EXCEPTION 'Expected 2 upserted catalogue embeddings, got %', v_upserted;
    END IF;

    -- 4. Direct DELETE from authenticated MUST fail cleanly
    SET LOCAL ROLE authenticated;
    BEGIN
        DELETE FROM public.catalogue_item_embeddings WHERE company_id = v_comp_a;
        RAISE EXCEPTION 'Direct DELETE on catalogue_item_embeddings succeeded for authenticated!';
    EXCEPTION WHEN insufficient_privilege THEN
        NULL;
    END;

    -- 5. Batched semantic search returns Tenant A matches ranked cleanly; Tenant B denied
    v_hits := public.search_catalogue_item_embeddings(
        v_comp_a,
        jsonb_build_array(
            jsonb_build_object('query_index', 0, 'embedding_text', v_vec_cable),
            jsonb_build_object('query_index', 1, 'embedding_text', v_vec_labour)
        ),
        'gemini-embedding-001:d1536:l2:v1',
        false,
        5
    );
    IF jsonb_array_length(v_hits) < 2 THEN
        RAISE EXCEPTION 'Expected semantic hits across batched query, got %', v_hits;
    END IF;

    BEGIN
        PERFORM public.search_catalogue_item_embeddings(
            v_comp_b,
            jsonb_build_array(jsonb_build_object('query_index', 0, 'embedding_text', v_vec_cable)),
            'gemini-embedding-001:d1536:l2:v1',
            false,
            5
        );
        RAISE EXCEPTION 'Cross-tenant semantic catalogue search unexpectedly succeeded!';
    EXCEPTION WHEN SQLSTATE '42501' THEN
        NULL;
    END;

    -- 6. Updating material name/specs automatically invalidates its stale embedding
    RESET ROLE;
    PERFORM set_config('request.jwt.claim.sub', v_owner_a::text, true);
    UPDATE public.materials
    SET specifications = '4C 16 sq mm Armoured Updated'
    WHERE id = v_mat_a1;

    SELECT COUNT(*) INTO v_rem
    FROM public.catalogue_item_embeddings
    WHERE company_id = v_comp_a AND item_type = 'material' AND item_id = v_mat_a1;
    IF v_rem <> 0 THEN
        RAISE EXCEPTION 'Expected material update to invalidate stale embedding, found % rows', v_rem;
    END IF;

    -- 7. Updating unit symbol automatically invalidates linked service embedding too
    UPDATE public.material_units
    SET symbol = 'Mtrs'
    WHERE id = v_unit_a;

    SELECT COUNT(*) INTO v_rem
    FROM public.catalogue_item_embeddings
    WHERE company_id = v_comp_a AND item_type = 'service' AND item_id = v_srv_a1;
    IF v_rem <> 0 THEN
        RAISE EXCEPTION 'Expected unit update to invalidate service embedding, found % rows', v_rem;
    END IF;

    -- 8. Archiving material & updating category invalidate cached embeddings automatically
    v_upserted := public.upsert_catalogue_item_embeddings(
        v_comp_a,
        jsonb_build_array(jsonb_build_object(
            'item_type', 'material',
            'item_id', v_mat_a1,
            'content_sha256', repeat('c', 64),
            'embedding_text', v_vec_cable
        ))
    );
    UPDATE public.materials SET is_active = false WHERE id = v_mat_a1;
    SELECT COUNT(*) INTO v_rem
    FROM public.catalogue_item_embeddings
    WHERE company_id = v_comp_a AND item_type = 'material' AND item_id = v_mat_a1;
    IF v_rem <> 0 THEN
        RAISE EXCEPTION 'Expected archiving material to invalidate embedding, found % rows', v_rem;
    END IF;

    UPDATE public.materials SET is_active = true WHERE id = v_mat_a1;
    PERFORM public.upsert_catalogue_item_embeddings(
        v_comp_a,
        jsonb_build_array(jsonb_build_object(
            'item_type', 'material',
            'item_id', v_mat_a1,
            'content_sha256', repeat('d', 64),
            'embedding_text', v_vec_cable
        ))
    );
    UPDATE public.material_categories SET name = 'Power Cables' WHERE id = v_cat_a;
    SELECT COUNT(*) INTO v_rem
    FROM public.catalogue_item_embeddings
    WHERE company_id = v_comp_a AND item_type = 'material' AND item_id = v_mat_a1;
    IF v_rem <> 0 THEN
        RAISE EXCEPTION 'Expected category rename to invalidate linked material embeddings, found % rows', v_rem;
    END IF;

    -- 9. Zero-norm vector is rejected safely (SQLSTATE 22023)
    BEGIN
        PERFORM public.upsert_catalogue_item_embeddings(
            v_comp_a,
            jsonb_build_array(jsonb_build_object(
                'item_type', 'material',
                'item_id', v_mat_a1,
                'content_sha256', repeat('e', 64),
                'embedding_text', (
                    SELECT '[' || string_agg('0.0', ',') || ']' FROM generate_series(1, 1536)
                )
            ))
        );
        RAISE EXCEPTION 'Zero-norm vector unexpectedly accepted!';
    EXCEPTION WHEN SQLSTATE '22023' THEN
        NULL;
    END;

    -- 10. Cross-tenant SELECT on catalogue_item_embeddings sees zero Tenant A rows under Tenant B JWT
    PERFORM public.upsert_catalogue_item_embeddings(
        v_comp_a,
        jsonb_build_array(jsonb_build_object(
            'item_type', 'material',
            'item_id', v_mat_a1,
            'content_sha256', repeat('f', 64),
            'embedding_text', v_vec_cable
        ))
    );
    PERFORM set_config('request.jwt.claim.sub', v_owner_b::text, true);
    SET LOCAL ROLE authenticated;
    SELECT COUNT(*) INTO v_rem
    FROM public.catalogue_item_embeddings
    WHERE company_id = v_comp_a;
    IF v_rem <> 0 THEN
        RAISE EXCEPTION 'RLS leak: Tenant B read % Tenant A embedding rows!', v_rem;
    END IF;
    RESET ROLE;
END $$;

ROLLBACK;
