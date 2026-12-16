-- WireQuote Read-Only Pre-Migration 0012 Audit
-- Execute this BEFORE applying 0012_quotation_lifecycle_advance_payments.sql in Supabase SQL Editor.
-- Strictly read-only: performs SELECT queries only.

-- 1. Legacy or non-draft status distribution across existing quotations
SELECT
    status,
    is_active,
    COUNT(*) AS row_count
FROM public.quotations
GROUP BY status, is_active
ORDER BY status, is_active;

-- 2. Inspect any existing quotations carrying legacy statuses ('approved', 'archived') or issued states
SELECT
    id,
    company_id,
    quotation_number,
    revision_number,
    parent_quotation_id,
    status,
    is_active,
    grand_total,
    created_at,
    updated_at
FROM public.quotations
WHERE status <> 'draft' OR is_active = false
ORDER BY created_at DESC;

-- 3. Check for any invalid grand_total or revision_number values prior to CHECK constraints
SELECT
    id,
    company_id,
    quotation_number,
    revision_number,
    grand_total
FROM public.quotations
WHERE grand_total < 0 OR revision_number < 1;

-- 4. Check for duplicate (company_id, COALESCE(parent_quotation_id, id), revision_number) before unique constraint
SELECT
    company_id,
    COALESCE(parent_quotation_id, id) AS candidate_root_id,
    revision_number,
    COUNT(*) AS dup_count
FROM public.quotations
GROUP BY company_id, COALESCE(parent_quotation_id, id), revision_number
HAVING COUNT(*) > 1;

-- 5. Verify existing company-assets objects respect the 2 MB image limit before 0013
SELECT
    id,
    name,
    bucket_id,
    (metadata->>'mimetype') AS mime_type,
    (metadata->>'size') AS size_bytes
FROM storage.objects
WHERE bucket_id = 'company-assets'
ORDER BY created_at DESC;
