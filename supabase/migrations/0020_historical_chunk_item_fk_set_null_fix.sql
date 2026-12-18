-- WireQuote Phase 4, Milestone 4.2 — Migration 0020:
-- Fix composite foreign key ON DELETE SET NULL action on historical_document_chunks.
-- Apply order: after 0019_historical_worker_security_hardening.sql.
--
-- Root cause:
--   Migration 0016 defined fk_hist_chunk_item_company as:
--     FOREIGN KEY (company_id, item_id)
--     REFERENCES public.historical_quotation_items(company_id, id)
--     ON DELETE SET NULL
--   In PostgreSQL, plain ON DELETE SET NULL sets ALL columns in a composite FK to NULL
--   when a parent row is deleted. Because historical_document_chunks.company_id is NOT NULL,
--   deleting historical_quotation_items inside save_historical_extraction_review or
--   persist_historical_extraction_result (after chunks have been indexed) raises:
--     SQLSTATE 23502: null value in column "company_id" of relation
--     "historical_document_chunks" violates not-null constraint
--
-- Fix:
--   Replace fk_hist_chunk_item_company using PostgreSQL column-list syntax
--   `ON DELETE SET NULL (item_id)` so item deletion clears ONLY item_id while
--   preserving company_id tenant ownership and full composite FK isolation.

BEGIN;

ALTER TABLE public.historical_document_chunks
    DROP CONSTRAINT IF EXISTS fk_hist_chunk_item_company;

ALTER TABLE public.historical_document_chunks
    ADD CONSTRAINT fk_hist_chunk_item_company
    FOREIGN KEY (company_id, item_id)
    REFERENCES public.historical_quotation_items(company_id, id)
    ON DELETE SET NULL (item_id);

COMMIT;
