-- WireQuote Pre-Migration Read-Only Audit for Migration 0007
-- Execute this READ-ONLY script in Supabase Dashboard SQL Editor BEFORE applying
-- 0007_materials_duplicate_protection.sql. Never modifies or deletes catalogue rows.

-- 1. Identify existing materials sharing normalized (company_id, name, brand, model_number)
SELECT
    company_id,
    lower(btrim(name)) AS normalized_name,
    lower(btrim(coalesce(brand, ''))) AS normalized_brand,
    lower(btrim(coalesce(model_number, ''))) AS normalized_model_number,
    count(*) AS row_count,
    array_agg(id ORDER BY created_at ASC, id ASC) AS material_ids,
    array_agg(coalesce(material_code, '<NULL>') ORDER BY created_at ASC, id ASC) AS material_codes,
    array_agg(coalesce(specifications, '<NULL>') ORDER BY created_at ASC, id ASC) AS specifications_list,
    array_agg(is_active ORDER BY created_at ASC, id ASC) AS active_states
FROM public.materials
GROUP BY
    company_id,
    lower(btrim(name)),
    lower(btrim(coalesce(brand, ''))),
    lower(btrim(coalesce(model_number, '')))
HAVING count(*) > 1
ORDER BY company_id, normalized_name;

-- 2. Identify uncoded (material_code IS NULL) rows that collide under the proposed
--    uq_materials_company_identity index (name + brand + model_number + specifications).
--    If any rows are returned here, resolve them manually before applying 0007.
SELECT
    company_id,
    lower(btrim(name)) AS normalized_name,
    lower(btrim(coalesce(brand, ''))) AS normalized_brand,
    lower(btrim(coalesce(model_number, ''))) AS normalized_model_number,
    lower(btrim(coalesce(specifications, ''))) AS normalized_specifications,
    count(*) AS uncoded_duplicate_count,
    array_agg(id ORDER BY created_at ASC, id ASC) AS material_ids,
    array_agg(is_active ORDER BY created_at ASC, id ASC) AS active_states
FROM public.materials
WHERE material_code IS NULL
GROUP BY
    company_id,
    lower(btrim(name)),
    lower(btrim(coalesce(brand, ''))),
    lower(btrim(coalesce(model_number, ''))),
    md5(lower(btrim(coalesce(specifications, '')))),
    lower(btrim(coalesce(specifications, '')))
HAVING count(*) > 1
ORDER BY company_id, normalized_name;

-- 3. Sanity-check normalized material_code uniqueness across all companies (should return 0 rows)
SELECT
    company_id,
    lower(btrim(material_code)) AS normalized_code,
    count(*) AS duplicate_code_count,
    array_agg(id ORDER BY created_at ASC, id ASC) AS material_ids
FROM public.materials
WHERE material_code IS NOT NULL
GROUP BY company_id, lower(btrim(material_code))
HAVING count(*) > 1
ORDER BY company_id, normalized_code;
