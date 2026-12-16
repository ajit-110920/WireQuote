# WireQuote Quotation Lifecycle, Revisions & Immutable Snapshots

## 1. Status State Machine

Quotations follow an explicit lifecycle persisted in `public.quotations.status`:

| Status | Editable? | Finalized Snapshot? | Permitted Outgoing Transitions |
| --- | --- | --- | --- |
| `draft` | Yes (while `is_active = true` and `is_finalized = false`) | No | `sent` (via `finalize_and_issue_quotation`), `expired` (editor) |
| `sent` | No | Yes | `accepted` (owner/admin), `rejected` (owner/admin), `expired` (editor), `superseded` (auto on revision) |
| `accepted` | No | Yes | Preserved on subsequent revision (creates new draft `-R(N+1)` cleanly at ₹ 0 received while keeping accepted commitment & payment ledger intact) |
| `rejected` | No | Yes | `superseded` (auto on revision) |
| `expired` | No | Optional | `superseded` (auto on revision) |
| `superseded` | No | Yes (historical) | Terminal for that revision |

Notes:
- Archive status is orthogonal (`is_active boolean` controlled solely via `set_quotation_active_state` for `owner`/`admin`). Archiving preserves the allocated quotation number cleanly and disables status transitions, finalization, revisions, or new payments until restored.
- Legacy statuses `approved` and `archived` from earlier drafts are migrated by `0012_quotation_lifecycle_advance_payments.sql` (`approved` → `accepted`; `archived` → `draft` with `is_active = false`), and `0014_quotation_lifecycle_constraint_fix.sql` removes the superseded `quotations_status_check` legacy constraint while preserving `chk_quotations_status`.

## 2. Role Permissions Matrix

| Operation | Owner | Admin | Estimator | Viewer |
| --- | --- | --- | --- | --- |
| View quotations, revisions, activity, snapshots | Yes | Yes | Yes | Yes (without `internal_notes` or payment `notes`) |
| Create / edit draft quotations & requested advance | Yes | Yes | Yes | No (`403`) |
| Finalize & Mark Sent | Yes | Yes | Yes | No (`403`) |
| Mark Expired (`draft`/`sent` → `expired`) | Yes | Yes | Yes | No (`403`) |
| Mark Accepted / Rejected (`sent` → `accepted`/`rejected`) | Yes | Yes | No (`403`) | No (`403`) |
| Create Revision (`-R2`, `-R3`, ...) | Yes | Yes | Yes | No (`403`) |
| Duplicate Quotation (`refresh_catalogue_rates` optional) | Yes | Yes | Yes | No (`403`) |
| Archive / Restore Quotation | Yes | Yes | No (`403`) | No (`403`) |
| Record Payment / Reverse Payment | Yes | Yes | No (`403`) | No (`403`) |

## 3. Recording "Sent" vs External Email Delivery

Finalizing and marking a quotation `sent` inside WireQuote locks document content, generates immutable PDF and DOCX artifacts, records immutable SHA-256 checksums, and logs `delivery_mode: "status_recorded_only"` in `quotation_activity_events`. WireQuote does **not** automatically send external emails or WhatsApp messages during finalization.

## 4. Company Business Timezone & Validity Policy

Each company configures an authoritative IANA `timezone` (default `'Asia/Kolkata'`) stored on `public.companies` and validated by both Pydantic `ZoneInfo` and PostgreSQL `pg_timezone_names`. All dashboard overdue checks (`overdue_sent_count`) and duplication business dates evaluate `public.get_company_business_date(company_id)` synchronously without background cron daemons.

## 5. Immutable Finalized Document Snapshots & HMAC Attestation (`0013`)

When `POST /api/v1/quotations/{id}/finalize` executes:
1. Preconditions (`is_active = true`, `status = 'draft'`, `is_finalized = false`, `expected_version`) are verified and abandoned/expired prior attempts on that quotation are cleaned up automatically via bounded finalization attempt tracking (`public.quotation_finalization_attempts`, max 3 active/uncleaned attempts, 15-minute expiration).
2. FastAPI registers a backend-attested finalization attempt (`public.begin_quotation_finalization_attempt`) signed with `HMAC-SHA256` (`private.document_signing_secrets` with RLS enabled and restricted `SECURITY DEFINER` verification).
3. FastAPI renders both PDF and DOCX from the saved draft (`status='sent'`, `is_draft=false`, `is_finalized=true`, `document_mode='finalized_snapshot'`) off the event loop (`_RENDER_SEMAPHORE`), computes SHA-256 digests, byte sizes, and canonical-JSON snapshot/template HMAC attestations, and uploads both artifacts write-once (`x-upsert: false`) to dedicated private bucket `quotation-documents` under `{company_id}/quotations/{quotation_id}/final/{attempt_uuid}/quotation.{pdf|docx}`. Storage RLS allows `INSERT` only for registered `pending` attempt paths and blocks `DELETE`/`UPDATE` for `pending` and `finalized` objects (`DELETE` is permitted solely after `abandon_quotation_finalization_attempt` marks a failed/expired attempt cleanable).
4. FastAPI re-downloads/verifies the uploaded Storage objects' SHA-256 digests and sizes, then invokes `public.finalize_and_issue_quotation(...)`, which locks the quotation row `FOR UPDATE`, verifies both PostgreSQL HMAC attestations (company, quotation, expected version, attempt, storage paths, SHA-256 checksums, byte lengths, canonical snapshot digest, canonical template/branding digest, expiration), inserts an append-only row into `public.quotation_document_snapshots`, transitions `status` to `'sent'`, and logs `quotation_finalized` + `quotation_sent`. If upload or finalization fails, `abandon_quotation_finalization_attempt` + Storage API cleanup run immediately.
5. Subsequent `GET /documents/pdf`, `GET /documents/docx`, and `GET /documents/preview` calls for a finalized quotation serve exact stored bytes from `quotation-documents` after verifying live SHA-256 digests — completely insulated from subsequent company logo, company profile, or template edits. Attempting `?template_id=...` on a finalized quotation returns `409 Conflict`.

## 6. Revisions & Duplication

- **Revisions (`POST /quotations/{id}/revisions`)**: Enforces linear revision history (`is_latest_revision = true`), allocates `BASE-R2`, `BASE-R3`, etc., enforces `(company_id, root_quotation_id, revision_number)` uniqueness, resets `status = 'draft'`, `is_finalized = false`, and `total_received = 0.00`, and copies `sections`, `items`, `internal_notes`, and customer/catalogue snapshots cleanly.
- **Duplication (`POST /quotations/{id}/duplicate`)**: Creates an independent root quotation draft with a freshly allocated company quotation number, optional customer reassignment, optional title/project/reference override, and optional active selling-rate refresh (`refresh_catalogue_rates`, strictly omitting confidential `purchase_price` / `cost_price`).
