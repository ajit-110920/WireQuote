-- WireQuote Phase 4, Milestone 4.3 — Pre-Migration Read-Only Audit for 0022_catalogue_matching.sql
-- Safe to run multiple times in Supabase Dashboard SQL Editor (read-only SELECTs only).

-- 1. Confirm prerequisite extensions & vector type exist
SELECT
    n.nspname AS extension_schema,
    e.extname,
    e.extversion
FROM pg_extension e
JOIN pg_namespace n ON n.oid = e.extnamespace
WHERE e.extname IN ('vector', 'pgcrypto');

-- 2. Confirm catalogue_item_embeddings does not yet exist
SELECT
    to_regclass('public.catalogue_item_embeddings') AS existing_catalogue_embeddings_table;

-- 3. Inspect active & archived catalogue volumes per company (zero sensitive cost tables touched)
SELECT
    c.id AS company_id,
    c.name AS company_name,
    (SELECT COUNT(*) FROM public.materials m WHERE m.company_id = c.id AND m.is_active = true) AS active_materials,
    (SELECT COUNT(*) FROM public.materials m WHERE m.company_id = c.id AND m.is_active = false) AS archived_materials,
    (SELECT COUNT(*) FROM public.services s WHERE s.company_id = c.id AND s.is_active = true) AS active_services,
    (SELECT COUNT(*) FROM public.services s WHERE s.company_id = c.id AND s.is_active = false) AS archived_services
FROM public.companies c
ORDER BY c.created_at ASC;
