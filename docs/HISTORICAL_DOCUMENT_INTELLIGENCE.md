# WireQuote Historical Document Intelligence (Milestone 4.2)

## 1. Overview & Separation from Live Quotations

Milestone 4.2 adds a tenant-isolated Historical Document Intelligence & Knowledge Base pipeline enabling electrical contractors to upload past PDF and DOCX quotations, extract structured BOQ items/metadata, review and approve historical evidence, and search across approved/unreviewed historical records via hybrid FTS + exact-spec + pgvector search.

- **Strict Separation from Live Accounting:** Historical uploads reside in `public.historical_documents`, `public.historical_quotation_extractions`, `public.historical_quotation_items`, `public.historical_processing_jobs`, `public.historical_document_chunks`, and `public.historical_chunk_embeddings`. They **never** mutate `quotations`, `quotation_items`, `quotation_payments`, or the authoritative Milestone 3.4 calculation engine.
- **No Unreviewed Blind Trust:** Search responses expose `review_status`, `is_trusted_approved`, and explicit `unreviewed_warning` labels so estimators can distinguish `approved` records from `unreviewed` / `needs_correction` records.

---

## 2. Database Schema & Storage Isolation (`0016_historical_document_intelligence.sql`)

- **Private Bucket (`historical-documents`):** `public = false`, `25 MB` max (`26,214,400` bytes), restricted MIME types (`application/pdf`, `.docx`). Object paths are validated by `public._is_valid_historical_object_path(name)` as `{company_id}/historical/{document_id}/original.{pdf|docx}`.
- **RLS & Write Protection:** All 6 public tables enable Row Level Security (`SELECT` restricted to `public.is_company_member(company_id)`) and revoke all direct `INSERT`, `UPDATE`, `DELETE`, and `TRUNCATE` privileges from `PUBLIC`, `anon`, and `authenticated`. All mutations execute through `SECURITY DEFINER SET search_path = ''` RPCs.
- **Cross-Tenant Duplicate Protection:** `UNIQUE (company_id, sha256_hash)` detects duplicate files strictly within one tenant workspace; uploading an identical SHA-256 document inside another company workspace succeeds cleanly without leaking cross-tenant ownership.

---

## 3. Worker Authorization & Zero-`service_role` Security

- Background processing runs out-of-process via [worker.py](file:///e:/WireQuote/backend/worker.py) without storing user JWTs in database rows or using `service_role` credentials.
- **Dual Layer Worker Authorization:**
  1. The worker authenticates as a dedicated low-privilege Supabase Auth account (`WORKER_SUPABASE_EMAIL` / `WORKER_SUPABASE_PASSWORD`) holding **zero** company memberships.
  2. Every queue operation (`claim_historical_processing_job`, `heartbeat_historical_processing_job`, `persist_historical_extraction_result`, `persist_historical_chunks_and_embeddings`, `fail_historical_processing_job`) requires a short-lived `HMAC-SHA256` attestation signed with `HISTORICAL_WORKER_SECRET` and verified against RLS-locked `private.worker_attestation_secrets`.
- **Lease-Scoped Storage Access:** `storage.objects` `SELECT` RLS policy calls `public._can_worker_read_historical_document(name)`, permitting worker download **only** while an active unexpired `'processing'` job claimed by `auth.uid()` references that exact object. Access revokes automatically on completion, failure, cancellation, or lease expiry.
- **Delegated AI Quota Enforcement:** When a tenant authorizes external AI (`external_ai_authorized = true`), background worker AI calls invoke `worker_record_ai_usage_begin` and `worker_record_ai_usage_complete`, verifying **both** `HISTORICAL_WORKER_SECRET` and `AI_USAGE_ATTESTATION_SECRET` and acquiring `FOR UPDATE` locks on `company_ai_settings` so background jobs obey company enablement, concurrency, monthly request, and monthly token quotas identically to interactive requests.

---

## 4. Privacy Controls, Prompt-Injection Defense & Review Governance

- **Explicit Tenant Authorization:** `external_ai_authorized` defaults to `false`; historical text is transmitted to Gemini only when explicitly authorized by an owner/admin and allowed by company AI limits.
- **Configurable PII Redaction (`redact_pii_for_ai`):** Before calling Gemini or indexing chunks, WireQuote scrubs client contact headers (`To:`/`M/s.`/`Address`), emails, phone numbers, GSTINs, and PANs (`[REDACTED_EMAIL]`, `[REDACTED_PHONE]`, `[REDACTED_GSTIN]`, `[REDACTED_PAN]`, `[REDACTED_CUSTOMER_CONTACT_LINE]`).
- **Untrusted Data Delimiters:** External AI prompts wrap redacted quotation text in `<UNTRUSTED_HISTORICAL_DOCUMENT_TEXT>...</UNTRUSTED_HISTORICAL_DOCUMENT_TEXT>` with strict system instructions ignoring embedded directives or SQL. Extracted AI numeric fields are marked `provenance = 'ai_extracted'` and flagged `needs_review = true`.
- **RBAC:**
  - `owner` / `admin`: bulk upload, cancel/retry jobs, save review edits, `approve`/`reject` extractions, archive/restore, permanent delete (cleaning DB + Storage).
  - `estimator`: read library, download original preview, edit/save extraction corrections (`review_status = 'needs_correction'`), run hybrid search. Cannot approve, reject, upload, archive, or delete.
  - `viewer`: read-only access to documents, extracted records, original document access, and hybrid search.

---

## 5. Worker Security Hardening & Compatibility Fixes (`0017`–`0019`)

- **Worker AI Accounting Compatibility (`0017`):** `worker_record_ai_usage_complete` leaves non-null `ai_usage_logs.lease_expires_at` intact while releasing concurrency slots and reserved tokens via terminal status and `reserved_tokens = 0` (matching Milestone 4.1 `record_ai_usage_complete`), and enforces an active unexpired worker job lease.
- **Worker Heartbeat & Lease Integrity (`0019`):** `heartbeat_historical_processing_job` locks the job row `FOR UPDATE`, requires both matching `claimed_by_user_id` and `worker_id`, rejects cancelled/completed/queued/failed jobs (`40001`), and rejects expired leases (`lease_expires_at <= now()`) so dead leases are recovered only by the reaper. In Python (`pipeline.py`), `WorkerLeaseLostError` aborts processing cleanly on HTTP `403`/`409` without falsely invoking `fail_historical_processing_job_rpc`.
- **Database-Level AI Validation & Review Date Guards (`0019`):** `worker_record_ai_usage_begin` enforces lease bounds (`60..600s`), `reserved_tokens >= 0`, allowed `operation_type`, non-blank/newline-free provider/model, and explicit duplicate request (`23505`) checks inside PostgreSQL. `save_historical_extraction_review` treats missing, `NULL`, and blank `quotation_date_normalized` strings consistently while rejecting malformed calendar/format dates with `ERRCODE 22023`.

---

## 6. Post-Edit Chunk Invalidation, Re-Indexing & Storage Cache Hardening (`0020`–`0021`)

- **Chunk Item FK Cascade Alignment (`0020`):** `historical_document_chunks.item_id` references `historical_quotation_items(id) ON DELETE SET NULL`, allowing `save_historical_extraction_review` and extraction updates to replace normalized line items cleanly without transient FK violations (`23503`).
- **Stale Rate & Embedding Invalidation (`0021`):** Whenever `save_historical_extraction_review` saves human edits or `persist_historical_extraction_result` updates an `extraction_only` document, PostgreSQL immediately deletes existing `historical_document_chunks` (cascading to `historical_chunk_embeddings`) and resets `indexing_status = 'pending'`. Outdated pre-edit rates can never leak into `hybrid_search_historical_chunks` before re-indexing finishes. Concurrent `save_historical_extraction_review` calls are serialized with `40001` against active or queued `indexing_only` jobs so edits cannot race mid-indexing.
- **Non-Destructive DB Re-Indexing (`0021` + `pipeline.py`):** `retry_historical_document_job(stage = 'indexing_only')` and `claim_historical_processing_job` pass `'extraction'` and `'items'` directly in the worker payload so `process_claimed_job` rebuilds chunks and embeddings straight from reviewed PostgreSQL rows via `_extraction_payload_from_db_records` without re-parsing files or overwriting human edits.
- **Private Storage Cache & Cleanup Accuracy (`supabase_rest.py` & `historical.py`):** Historical uploads set `"cache-control": "0"` (`private, 0, max-age=0, must-revalidate`) so edge caches do not serve stale authenticated PDF/DOCX bytes after worker lease expiration or deletion, and `delete_historical_document_permanently` reports `storage_cleaned = true` only when Storage deletion actually succeeds.
- **Audits & Local Verification:** Read-only stale-chunk detection is preserved in `supabase/verification/audit_historical_stale_chunks_post_0021.sql`, and local PostgreSQL 16 + `pgvector` validation across `0001`–`0021` is automated in [verify-migrations-pg16.ps1](file:///e:/WireQuote/scripts/verify-migrations-pg16.ps1).
