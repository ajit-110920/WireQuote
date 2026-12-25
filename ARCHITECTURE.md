# WireQuote — System Architecture

## 1. Architectural Overview

WireQuote follows a decoupled client-server SaaS architecture with strict separation between presentation, API orchestration, persistence, and document rendering:

```text
┌──────────────────────────────────────────────────────────┐
│                  Frontend (React + Vite)                 │
│  TypeScript • Tailwind CSS • shadcn/ui (Phase 2+)        │
└────────────────────────────┬─────────────────────────────┘
                             │ HTTPS / JSON (REST API)
                             ▼
┌──────────────────────────────────────────────────────────┐
│                 Backend API (FastAPI)                    │
│  Config • Auth Verification • Tenant Guard • Services    │
│  Calculation Engine • ReportLab (PDF) • python-docx      │
└──────────────┬───────────────────────────┬───────────────┘
               │                           │
               ▼                           ▼
┌─────────────────────────────┐  ┌─────────────────────────┐
│    Supabase Platform        │  │  External AI Provider   │
│  • PostgreSQL + RLS         │  │  (Server-side only)     │
│  • Supabase Auth (JWT)      │  └─────────────────────────┘
│  • Supabase Storage         │
└─────────────────────────────┘
```

## 2. Phase 1 Implemented Architecture

Phase 1 establishes the verified communication spine without premature feature coupling:

### Backend (`backend/`)
- **`app/core/config.py`**: Loads typed runtime settings via `pydantic-settings` (`APP_NAME`, `APP_ENV`, `APP_VERSION`, `API_V1_PREFIX`, `CORS_ORIGINS`), reading from `backend/.env` when present.
- **`app/api/routes/health.py`**: Exposes `GET /api/v1/health` (and `GET /health`) returning `HealthResponse` (`status`, `service`, `version`, `environment`, `timestamp`).
- **`app/main.py`**: `create_app()` factory initializes FastAPI, configures `CORSMiddleware` from environment origins, and mounts routers cleanly.
- **`tests/test_health.py`**: Verifies endpoint status codes, JSON payload contract, CORS headers, and settings parsing using `fastapi.testclient.TestClient`.

### Frontend (`frontend/`)
- **`vite.config.ts`**: Configures React, `@tailwindcss/vite`, and `@/*` path resolution ready for `shadcn/ui` components.
- **`src/types/health.ts`**: Defines the `HealthStatus` TypeScript contract matching the backend schema.
- **`src/lib/api.ts`**: Centralizes `VITE_API_BASE_URL` resolution and typed `fetchHealthStatus()` requests with `AbortSignal` support and explicit error handling.
- **`src/App.tsx`**: Minimal Phase 1 diagnostic shell displaying connection status, backend metadata, error feedback, and a manual re-check action.

## 3. Planned Multi-Tenant Isolation Design (Upcoming Phases)

1. **Identity & Tenant Resolution:** Users authenticate via Supabase Auth; backend endpoints validate the JWT and resolve the caller's authorized `company_id` membership.
2. **Defense-in-Depth Isolation:**
   - **Database Layer:** Every tenant-owned table includes `company_id` with PostgreSQL Row-Level Security (RLS) policies restricting rows to the active tenant.
   - **API / Service Layer:** Repository and service queries explicitly filter by verified `company_id` derived from authenticated context—never from untrusted client parameters alone.
   - **Storage Layer:** Tenant assets (company logos, exported quotations) are partitioned under company-scoped storage prefixes with signed URLs or policy checks.
3. **Secret & Key Boundary:** Service role keys and AI provider keys remain strictly in backend environment variables and are never exposed to the browser bundle (`VITE_*` variables are restricted to public client values only).

## 4. Coding & Maintainability Conventions

- Keep backend routes thin; isolate business logic in dedicated service modules as features are added.
- Maintain strict TypeScript compilation (`tsc -b`) and linting (`oxlint`) on the frontend.
- Keep dependency trees reproducible with `backend/requirements.lock` and `frontend/package-lock.json`.

## 5. Phase 3 Implemented Architecture (Multi-Tenant Catalogue, Quotations, Documents & Lifecycle)

- **Database Schema (`0001`–`0014`):** PostgreSQL + strict RLS across `profiles`, `companies`, `company_members`, `customers`, `material_*` + `material_costs`, `service_*` + `service_costs`, `quotations` + `quotation_sections`/`items`/`internal_notes`/`number_sequences`, `quotation_document_templates`, `quotation_payments`, `quotation_activity_events`, `quotation_finalization_attempts`, and `quotation_document_snapshots` (plus `private.document_signing_secrets` with RLS enabled and `0014` removing legacy `quotations_status_check`).
- **Financial, Lifecycle & Snapshot Boundaries:** Draft writes, status transitions, finalization, revisions, payments, and reversals execute exclusively through `SECURITY DEFINER SET search_path = ''` RPCs under `SELECT ... FOR UPDATE` with explicit role checks and immutable audit/ledger triggers. Finalized snapshots are bound by deterministic canonical-JSON HMAC-SHA256 backend attestation (`begin_quotation_finalization_attempt` + `finalize_and_issue_quotation`) verified inside PostgreSQL before committing immutable rows. Company IANA timezones (`Asia/Kolkata` default) are backed by `pg_timezone_names` and pinned `tzdata` on Windows/Linux hosts.
- **Document & Storage Pipeline:** Shared Pydantic `QuotationDocumentData` model drives `ReportLab 5.1.3` PDF and `python-docx 1.2.0` DOCX renderers and routes. Private `company-assets` storage uses company-prefixed RLS for `logo`, `letterhead`, and `signature` assets, while dedicated private bucket `quotation-documents` stores write-once finalized artifacts (`{company_id}/quotations/{quotation_id}/final/{attempt_id}/quotation.{pdf|docx}`) with attempt-bound upload/cleanup policies and SHA-256 verification on retrieval.
- **Frontend Code-Splitting (`App.tsx` + `vite.config.ts`):** All workspace pages and heavy modals load lazily via `React.lazy`/`Suspense` with Vite/Rolldown vendor chunking (`vendor-react`, `vendor-supabase`), keeping every chunk well below the `500 kB` threshold (initial app entry `48.75 kB` / `12.19 kB` gzip; initial route total `525.89 kB` raw / `151.19 kB` gzip; `0` build warnings).
- **Reference Specifications:** See [docs/QUOTATION_CALCULATION_ENGINE.md](docs/QUOTATION_CALCULATION_ENGINE.md), [docs/QUOTATION_DOCUMENT_GENERATION.md](docs/QUOTATION_DOCUMENT_GENERATION.md), [docs/QUOTATION_LIFECYCLE.md](docs/QUOTATION_LIFECYCLE.md), and [docs/QUOTATION_PAYMENT_TRACKING.md](docs/QUOTATION_PAYMENT_TRACKING.md).

## 6. Phase 4 Implemented AI Infrastructure (Milestone 4.1)

- **Provider-Independent AI Core (`backend/app/services/ai/`):** `AIProvider` abstraction (`base.py`), provider-neutral Pydantic contracts & secret redaction (`models.py`), conservative pricing (`pricing.py`), resilient execution (`executor.py` with bounded exponential backoff + jitter + `Retry-After` honoring and zero retries on permanent errors, optional `thinking_level`), and `GeminiAIProvider` (`gemini_provider.py` backed by `google-genai==3.11.1` `client.aio` async calls with per-loop client reuse and `aclose_all()` shutdown cleanup).
- **Database Schema & Isolated HMAC Usage Accounting (`0015_ai_infrastructure.sql`):** `company_ai_settings` and `ai_usage_logs` (storing no raw prompts or responses) enforce RLS `SELECT` isolation, revoke direct client writes, and require backend-attested `HMAC-SHA256` RPC calls (`record_ai_usage_begin` / `record_ai_usage_complete` using `private._verify_ai_usage_attestation_hmac` and RLS-protected `private.ai_usage_signing_secrets` isolated from quotation signing keys) for atomic concurrency leases and monthly request/token quotas.
- **Controlled API & Frontend Controls:** Exposes `GET /api/v1/ai/status`, `GET /api/v1/ai/usage`, `PATCH /api/v1/ai/settings` (`owner`/`admin`), `GET /api/v1/ai/models/verify` (`owner`/`admin`, free metadata check), and synthetic `POST /api/v1/ai/smoke-test` (`owner`/`admin`), surfaced cleanly in `AISettingsSection` inside [CompanySettingsPage.tsx](frontend/src/pages/CompanySettingsPage.tsx). See [docs/AI_INFRASTRUCTURE.md](docs/AI_INFRASTRUCTURE.md).
- **Historical Document Intelligence (`0016`–`0021`, Milestone 4.2):** Isolates historical PDF/DOCX uploads inside private Storage (`historical-documents`, 25 MB limit, `cache-control: 0` on upload so deletes/revocations are never served from stale edge caches) and six RLS-protected tables (`historical_documents`, `historical_quotation_extractions`, `historical_quotation_items`, `historical_processing_jobs`, `historical_document_chunks`, `historical_chunk_embeddings` using `extensions.vector(1536)` + HNSW) with zero `service_role` usage and strict separation from live `quotations`. Background processing runs via [worker.py](backend/worker.py) authenticated as a dedicated zero-membership user (`WORKER_SUPABASE_*`) paired with short-lived `HMAC-SHA256` attestations (`private.worker_attestation_secrets`), lease-scoped Storage reads (`_can_worker_read_historical_document`), `FOR UPDATE` unexpired-lease heartbeat enforcement, DB-validated delegated AI quota locks (`worker_record_ai_usage_begin`/`complete`), `ON DELETE SET NULL` item-to-chunk FK integrity (`0020`), automatic stale chunk/embedding invalidation on human review edits + non-destructive `indexing_only` DB re-indexing (`0021`), PII redaction, defensive review date parsing, and weighted RRF hybrid search (`hybrid_search_historical_chunks`). Reusable Docker PG16+`pgvector` verification lives in [verify-migrations-pg16.ps1](scripts/verify-migrations-pg16.ps1). See [docs/HISTORICAL_DOCUMENT_INTELLIGENCE.md](docs/HISTORICAL_DOCUMENT_INTELLIGENCE.md), [docs/DOCUMENT_PROCESSING_PIPELINE.md](docs/DOCUMENT_PROCESSING_PIPELINE.md), and [docs/HYBRID_RETRIEVAL.md](docs/HYBRID_RETRIEVAL.md).
- **Intelligent Catalogue Matching (`0022`, Milestone 4.3):** Reusable deterministic-first, electrical-domain-guarded hybrid matching engine ([backend/app/services/catalogue_matching/](backend/app/services/catalogue_matching/matcher.py) and `/api/v1/catalogue/match*`) matching contractor requirements to active `materials` and `services` while preserving strict cost confidentiality (`material_costs`/`service_costs` excluded), server-authoritative selling prices, and separation from Milestone 4.5 rate estimation. Uses `public.catalogue_item_embeddings` (`extensions.vector(1536)` + HNSW) with content-hash deduplication, automatic invalidation triggers across material/service/category/unit tables, batched semantic RPC retrieval (`search_catalogue_item_embeddings`), approved-only Milestone 4.2 historical terminology citations, graceful offline/quota fallback, and interactive confirmation/manual fallback inside [CatalogueMatchAssistant.tsx](frontend/src/components/quotations/CatalogueMatchAssistant.tsx) on [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx). See [docs/CATALOGUE_MATCHING.md](docs/CATALOGUE_MATCHING.md).
- **Natural Language Quotation Builder (Milestone 4.4) & Draft Idempotency (`0023`, Live-Verified):** Reuses `0001`–`0022` schema/RPCs, Milestone 4.3 batched catalogue matching (with `point_wiring`, `cable_gland`, and `lug` family precedence in `specs.py`, batched `<=100` items per matching call for large BOQs), Milestone 4.2 approved-only historical terminology suggestions (rate text stripped), and authoritative `Decimal` calculations (`quotation_calculator.py` + `amount_in_words.py`). Exposes `POST /api/v1/quotations/nl-generate` (`require_quotation_editor`) backed by `backend/app/services/nl_quotation/` (`parser.py` for EN/HI/MR/Romanized fallback, PII redaction, prompt-injection defense, comma-joined commercial footer skipping, spec-vs-qty separation, and BOQ chunking; `builder.py` for Gemini structured output via `ReliableAIExecutor`, cross-chunk commercial terms extraction, clarification preservation, duplicate/double-charging warnings, and zero auto-persistence). Durable draft creation idempotency lives in `0023_quotation_draft_idempotency.sql` (`quotation_draft_idempotency_keys` + `save_quotation_draft_idempotent` with advisory lock and authoritative DB-side `extensions.digest` SHA-256 hash; deterministic `uuid5(client_request_id, ...)` line/section IDs in `quotations.py`). Frontend lazy workspace lives at `/quotations/ai` ([NLQuotationBuilderPage.tsx](frontend/src/pages/NLQuotationBuilderPage.tsx)) with user-scoped `sessionStorage` retry recovery ([idempotency.ts](frontend/src/lib/idempotency.ts), cleared on `signOut()`). See [docs/NATURAL_LANGUAGE_QUOTATION_BUILDER.md](docs/NATURAL_LANGUAGE_QUOTATION_BUILDER.md).
- **Intelligent Rate Suggestions (`0024`, Milestone 4.5, Live-Verified):** Deterministic, zero-AI-call selling rate recommendation engine (`backend/app/services/rate_suggestions/` + `/api/v1/rates/*`) combining weighted median, MAD outlier downweighting, exponential recency decay, status reliability (`accepted > issued > approved_historical_doc`), `Decimal` GST/discount normalization (never double-deducted), safe unit conversions, and strict Milestone 4.3 electrical spec/conductor/wattage/scope conflict rejection. Confidential `company_rate_settings` and `profitability` (margin vs markup, below-cost warnings) are strictly `owner`/`admin`-only (`null` for `estimator`/`viewer`); `rate_suggestion_feedback` is isolated from evidence to prevent feedback loops. Integrated into both [NLQuotationBuilderPage.tsx](frontend/src/pages/NLQuotationBuilderPage.tsx) (with explicit bulk accept confirmation + financial impact preview) and [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx) via [RateSuggestionPanel.tsx](frontend/src/components/quotations/RateSuggestionPanel.tsx). See [docs/INTELLIGENT_RATE_SUGGESTIONS.md](docs/INTELLIGENT_RATE_SUGGESTIONS.md).
- **Conversational AI Assistant (`0025`, Milestone 4.6, Live-Verified):** Private per-`(company_id, user_id)` conversational assistant persisted via additive migration `0025_conversational_assistant.sql` (`assistant_conversations`, `assistant_messages`, `assistant_action_proposals`, `assistant_action_executions`) with strict RLS, `SELECT`-only direct grants, and single-transaction atomic `SECURITY DEFINER SET search_path = ''` RPC **`execute_assistant_proposal_atomic`** (advisory xact lock, `request_sha256` replay/conflict check, `can_edit_company_quotations` revalidation, DB-derived confidential-free snapshots preserving `quotation_internal_notes.notes` strictly in-DB, `save_quotation_draft(...)`, status transition, and audit row in one transaction). Reuses Milestones 4.1–4.5 via deterministic-first multilingual orchestration (`backend/app/services/assistant/` + `/api/v1/assistant/*`), strict Pydantic allowlisted action schemas, prompt-injection/XSS/SQLi sanitization, prohibited auto-action blocking, finalized quotation immutability checks, owner/admin-only confidential cost/profitability guards, and optional bounded `ReliableAIExecutor` Gemini fallback. Frontend workspace lives at `/assistant` ([AssistantPage.tsx](frontend/src/pages/AssistantPage.tsx) + [AssistantProposalCard.tsx](frontend/src/components/assistant/AssistantProposalCard.tsx)) with an **Ask AI Assistant** entry point in [QuotationEditorPage.tsx](frontend/src/pages/QuotationEditorPage.tsx). See [docs/CONVERSATIONAL_AI_ASSISTANT.md](docs/CONVERSATIONAL_AI_ASSISTANT.md).

