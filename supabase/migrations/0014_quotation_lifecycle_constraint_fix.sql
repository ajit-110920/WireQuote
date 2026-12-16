-- WireQuote Phase 3, Milestone 3.6 — Migration 0014:
-- Drop Incompatible Legacy quotations_status_check Constraint from 0008.
-- Root Cause:
--   0008_quotations.sql defined an inline column CHECK constraint auto-named `quotations_status_check`
--   allowing ('draft', 'sent', 'approved', 'rejected', 'expired', 'archived').
--   PostgreSQL pg_get_constraintdef() formats IN (...) as `= ANY (ARRAY[...])`, so 0012's
--   `ILIKE '%status IN%'` filter missed dropping `quotations_status_check` when adding `chk_quotations_status`.
-- Preserves all financial integrity constraints, RLS policies, triggers, and concurrency controls.
-- Does NOT modify previously applied migrations 0001-0013.

BEGIN;

-- 1. Drop only the confirmed incompatible legacy status CHECK constraint from 0008
ALTER TABLE public.quotations
    DROP CONSTRAINT IF EXISTS quotations_status_check;

-- 2. Ensure the authoritative Milestone 3.6 lifecycle CHECK constraint remains enforced
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        WHERE c.conrelid = 'public.quotations'::regclass
          AND c.conname = 'chk_quotations_status'
    ) THEN
        ALTER TABLE public.quotations
            ADD CONSTRAINT chk_quotations_status
            CHECK (status IN ('draft', 'sent', 'accepted', 'rejected', 'expired', 'superseded'));
    END IF;
END $$;

COMMIT;
