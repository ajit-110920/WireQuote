-- ============================================================================
-- Read-Only Pre-Migration Audit for 0024_rate_suggestions_feedback.sql
-- Safe to run repeatedly in Supabase SQL Editor. Modifies zero data.
-- ============================================================================

-- 1. Check whether Milestone 4.5 tables or RPCs already exist
SELECT
    pg_catalog.to_regclass('public.company_rate_settings') AS rate_settings_table_exists,
    pg_catalog.to_regclass('public.rate_suggestion_feedback') AS feedback_table_exists,
    EXISTS (
        SELECT 1
        FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname = 'record_rate_suggestion_feedback'
    ) AS feedback_rpc_exists,
    EXISTS (
        SELECT 1
        FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND p.proname = 'upsert_company_rate_settings'
    ) AS settings_rpc_exists;

-- 2. Baseline counts of eligible quotation and historical evidence per company
SELECT
    company_id,
    status,
    COUNT(*) AS quotation_count
FROM public.quotations
WHERE is_active = true
GROUP BY company_id, status
ORDER BY company_id, status;
