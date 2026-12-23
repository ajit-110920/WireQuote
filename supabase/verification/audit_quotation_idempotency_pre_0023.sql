-- ============================================================================
-- Read-Only Pre-Migration Audit for 0023_quotation_draft_idempotency.sql
-- Safe to run repeatedly in Supabase SQL Editor. Modifies zero data.
-- ============================================================================

-- 1. Check whether the idempotency table or RPC already exists
SELECT
    pg_catalog.to_regclass('public.quotation_draft_idempotency_keys') AS idempotency_table_exists,
    EXISTS (
        SELECT 1
        FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname = 'save_quotation_draft_idempotent'
    ) AS idempotent_rpc_exists;

-- 2. Verify existing save_quotation_draft 7-argument signature is present
SELECT
    n.nspname AS schema_name,
    p.proname AS function_name,
    pg_catalog.pg_get_function_identity_arguments(p.oid) AS identity_args,
    p.prosecdef AS is_security_definer
FROM pg_catalog.pg_proc p
JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname = 'save_quotation_draft';

-- 3. Check current quotation count per company (baseline sanity check)
SELECT
    company_id,
    COUNT(*) AS total_quotations,
    MIN(created_at) AS oldest_created_at,
    MAX(created_at) AS newest_created_at
FROM public.quotations
GROUP BY company_id
ORDER BY company_id;
