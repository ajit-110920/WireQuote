-- WireQuote Read-Only Pre-Migration 0014 Constraint Audit
-- Execute this BEFORE applying 0014_quotation_lifecycle_constraint_fix.sql in Supabase SQL Editor.
-- Strictly read-only: performs SELECT queries only.

-- 1. List all CHECK constraints on public.quotations with exact definitions
SELECT
    c.conname AS constraint_name,
    c.contype AS constraint_type,
    c.convalidated AS is_validated,
    pg_get_constraintdef(c.oid) AS constraint_definition
FROM pg_constraint c
JOIN pg_class r ON r.oid = c.conrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'public'
  AND r.relname = 'quotations'
  AND c.contype = 'c'
ORDER BY c.conname;

-- 2. Inspect all triggers currently attached to public.quotations
SELECT
    t.tgname AS trigger_name,
    p.proname AS trigger_function,
    t.tgenabled AS enabled_mode
FROM pg_trigger t
JOIN pg_proc p ON p.oid = t.tgfoid
JOIN pg_class r ON r.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = r.relnamespace
WHERE n.nspname = 'public'
  AND r.relname = 'quotations'
  AND NOT t.tgisinternal
ORDER BY t.tgname;

-- 3. Check current distribution of quotation status values before removing quotations_status_check
SELECT
    status,
    is_active,
    is_finalized,
    COUNT(*) AS row_count
FROM public.quotations
GROUP BY status, is_active, is_finalized
ORDER BY status, is_active, is_finalized;
