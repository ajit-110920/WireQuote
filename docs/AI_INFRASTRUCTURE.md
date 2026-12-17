# WireQuote AI Infrastructure (Milestone 4.1)

## 1. Architectural Overview

WireQuote isolates AI provider integration behind a modular, provider-independent backend layer (`backend/app/services/ai/`) so future features (RAG retrieval and AI-assisted quotation drafting in Phase 4) never depend directly on vendor SDK types.

```text
Frontend (CompanySettingsPage / AISettingsSection)
   │  HTTPS + Supabase JWT + X-Company-ID (status / usage / limits / smoke-test only)
   ▼
FastAPI Routes (backend/app/api/routes/ai.py)
   │
   ▼
ReliableAIExecutor (executor.py)
   ├── Pre-flight guards (AI_ENABLED, credentials, deprecated model check, max input tokens)
   ├── PostgreSQL Attested Usage Begin/Complete (0015_ai_infrastructure.sql + HMAC-SHA256)
   ├── Bounded Exponential Backoff + Jitter + Retry-After
   └── AIProvider Interface (base.py)
          └── GeminiAIProvider (gemini_provider.py · google-genai==3.11.1 · client.aio)
```

---

## 2. Provider Abstraction & Supported Models

- **`AIProvider` (`backend/app/services/ai/base.py`)**: Defines `generate_text`, `generate_structured`, `generate_embeddings`, and `aclose` returning provider-independent Pydantic models (`AITextResponse`, `AIStructuredResponse[T]`, `AIEmbeddingResponse`, `AITokenUsage`).
- **`GeminiAIProvider` (`backend/app/services/ai/gemini_provider.py`)**: Uses the official asynchronous Google GenAI Python SDK (`google-genai==3.11.1`, `client.aio.models.generate_content` / `embed_content`) with `HttpOptions(timeout=..., retry_options=HttpRetryOptions(attempts=1))` so SDK calls never block the FastAPI event loop and per-loop clients are cleanly closed via `await GeminiAIProvider.aclose_all()` on application shutdown.
- **Model Governance & Verification**: Deprecated model identifiers (`gemini-1.5-*`, `gemini-2.0-*`, `gemini-2.5-*`, `gemini-4-argon`, `text-embedding-004`) are rejected at startup configuration validation and pre-flight checks. Default Gemini Developer API models verified against official Gemini API documentation are `gemini-4-hydrogen` (1,048,576 context / 65,536 max output, supports structured outputs) and `gemini-embedding-001` (text embeddings). Antigravity IDE model choices are never assumed to match external API key access; owners/admins can inspect runtime availability via `GET /api/v1/ai/models/verify` (`client.aio.models.get`, zero generation cost).

---

## 3. Configuration & Non-AI Resilience

Settings in `backend/app/core/config.py`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AI_ENABLED` | `false` | Master server switch allowing non-AI features to run even when AI is disabled |
| `AI_PROVIDER` | `gemini` | Active provider identifier |
| `GEMINI_API_KEY` | `None` | Server-only API credential (`repr=False`, redacted, never returned to frontend) |
| `AI_GENERATION_MODEL` | `gemini-4-hydrogen` | Default text/structured model |
| `AI_EMBEDDING_MODEL` | `gemini-embedding-001` | Default embedding model |
| `AI_REQUEST_TIMEOUT_SECONDS` | `30.0` | Per-attempt timeout (`1.0`–`120.0`s) |
| `AI_TOTAL_TIMEOUT_SECONDS` | `90.0` | Hard bounded overall execution deadline (`5.0`–`300.0`s, `>= AI_REQUEST_TIMEOUT_SECONDS`) |
| `AI_MAX_RETRIES` | `3` | Maximum retry attempts (`0`–`5`) for transient failures only |
| `AI_MAX_OUTPUT_TOKENS` | `2048` | Upper output token limit (`64`–`65536`) |
| `AI_MAX_INPUT_TOKENS` | `16384` | Conservative pre-flight input token cap |
| `AI_MAX_RESPONSE_BYTES` | `65536` | Upper serialized UTF-8 response size guard |
| `AI_USAGE_ATTESTATION_KEY_ID` | `ai-v1` | Key ID for isolated AI usage signing secret (`private.ai_usage_signing_secrets`) |
| `AI_USAGE_ATTESTATION_SECRET` | `None` | Dedicated 32+ char AI HMAC secret (isolated from `QUOTATION_ATTESTATION_SECRET`) |
| `AI_USAGE_ATTESTATION_TTL_SECONDS` | `300` | Attestation expiry window (`60`–`900`s) |

---

## 4. Request Lifecycle, Atomic Reservations, Retries & Lease Consistency

1. `ReliableAIExecutor` verifies global `AI_ENABLED`, server API credentials, dedicated AI signing secret, model validity, and conservative input size bounds (`~3 chars/token`) before calling PostgreSQL or the provider.
2. PostgreSQL `public.record_ai_usage_begin(...)` acquires `SELECT ... FOR UPDATE` on `public.company_ai_settings`, reaps expired leases (`lease_expires_at < now()` -> `'timed_out'`, `reserved_tokens = 0`, `usage_is_partial = true`), checks `is_ai_enabled`, checks `max_concurrent_requests`, checks `monthly_request_limit`, atomically reserves `reserved_tokens = estimated_input_tokens + effective_max_output_tokens` (or `estimated_input_tokens` for embeddings) against `(committed_consumed + active_reserved + new_reserved) <= monthly_token_limit`, and writes `'in_progress'` with `lease_expires_at = now() + make_interval(secs => lease_seconds)` where `lease_seconds = min(600, max(60, ceil(AI_TOTAL_TIMEOUT_SECONDS) + 30))`. Because the DB lease strictly exceeds the overall Python deadline (`AI_TOTAL_TIMEOUT_SECONDS`) by at least `30s`, active requests cannot prematurely lose concurrency or token reservations.
3. Retryable failures (`rate_limit` with bounded `Retry-After`, `network`, `timeout`, `temporary_provider_error`) retry up to `AI_MAX_RETRIES` with bounded exponential backoff + jitter (`0.5s * 2^attempt`, capped at `8.0s`) only while remaining deadline (`AI_TOTAL_TIMEOUT_SECONDS`) leaves sufficient budget for sleep + execution.
4. Permanent failures (`authentication`, `invalid_model`, `invalid_request`, `quota_exhausted`, `safety_blocked`, `invalid_structured_response`, `response_too_large`, `disabled`, `not_configured`, `cancelled`) **never retry**.
5. One logical `request_id` settles once via `record_ai_usage_complete(...)` (duplicate settlement rejects with `40001`), recording `attempt_count`, accumulating known tokens across attempts, releasing `reserved_tokens = 0`, setting `usage_is_partial = true` whenever any attempt failed/timed out without reporting `usage_metadata`, and keeping `estimated_cost_usd = NULL` whenever usage is partial or pricing is unverified.

> **Application Quota vs. Provider Billing Variance:** Atomic token reservation (`estimated_input_tokens + max_output_tokens`) strongly bounds concurrent overshoots against `monthly_token_limit`, but cannot guarantee exact parity with Google Gemini billing due to tokenizer differences, hidden system/thinking tokens (`thoughts_token_count`), or provider-side execution prior to client timeout/cancellation.

---

## 5. Structured Output Validation & Security Boundaries

- Structured calls supply JSON Schema derived from strict Pydantic models (`response_mime_type="application/json"`, `response_json_schema=...`), enforce `AI_MAX_RESPONSE_BYTES`, and validate responses via `model_validate_json`.
- **Untrusted Data Rule:** All AI output is treated as untrusted input. AI responses never execute SQL, modify financial totals, alter quotation state, or bypass existing RBAC / PostgreSQL checks.
- **Controlled Endpoints Only:** WireQuote exposes only `GET /api/v1/ai/status`, `GET /api/v1/ai/usage`, `PATCH /api/v1/ai/settings` (owner/admin), `GET /api/v1/ai/models/verify` (owner/admin, zero generation cost), and synthetic `POST /api/v1/ai/smoke-test` (owner/admin, zero customer/company data transmitted).

---

## 6. Trusted Usage-Recording Mechanism & Signing Key Isolation (`0015_ai_infrastructure.sql`)

- **Database Privilege Boundary:** `company_ai_settings` and `ai_usage_logs` enable RLS restricting `SELECT` to active members (`public.is_company_member(company_id)`). Direct `INSERT`, `UPDATE`, and `DELETE` privileges from `PUBLIC`, `anon`, and `authenticated` are revoked, backed by `guard_ai_usage_log_mutations()` trigger.
- **Isolated AI Signing Keys (Zero `service_role`):** AI usage attestation uses dedicated `AI_USAGE_ATTESTATION_SECRET` / `private.ai_usage_signing_secrets` (with RLS enabled and all API privileges revoked) verified via `private._verify_ai_usage_attestation_hmac(...)` enforcing strict `wirequote:ai-usage-begin:v2` and `wirequote:ai-usage-complete:v2` domain prefixes. An AI signing key cannot authorize quotation finalization (`private.document_signing_secrets`), and a quotation key cannot authorize AI usage RPCs.
- **Privacy Guarantee:** `ai_usage_logs` has **no** prompt or response columns; `redact_sensitive_text()` strips `AIza...`, `Bearer ...`, `x-goog-api-key`, query keys, and configured API keys from logs and errors.

---

## 7. Phase 4 Future Integration Points (Milestones 4.2+)

- **Tenant-Scoped RAG (Milestone 4.2+):** Future embedding indexing and retrieval of company materials, services, and historical quotations will invoke `ReliableAIExecutor.generate_embeddings()` while filtering vector stores strictly by `company_id`, enforcing RBAC (never exposing confidential `purchase_price` / `cost_price` to estimators/viewers or prompts), and wrapping untrusted customer/project documents in explicit prompt-injection data delimiters before feeding structured Pydantic quotation draft extractors.

---

## 8. Live Verification Findings & Limitations (Milestone 4.1)

- **Verified Live Gemini Models (`RUN_LIVE_AI_MODEL_CHECK=true`):**
  - `gemini-4-hydrogen` (`generateContent`, `input_token_limit=1048576`, `output_token_limit=65536`).
  - `gemini-embedding-001` (`embedContent`, `input_token_limit=2048`).
- **Verified Live Gemini Smoke Telemetry (`RUN_LIVE_AI_SMOKE=true`):**
  - Text generation (`thinking_level="low"`): `2117 ms`, `47` input / `6` output / `53` total tokens.
  - Structured JSON generation + Pydantic validation (`thinking_level="low"`): `1900 ms`, `332` input / `46` output / `441` total tokens.
  - Embeddings (`gemini-embedding-001`): `480 ms`, **`3072` dimensions**; Gemini Developer API did not return token counts (`input_tokens=None`, `total_tokens=None`), accurately preserved without fabrication.
  - Error handling: non-existent model ID raised redacted `AIError(category="invalid_model", http_status=502, retryable=False)`.
- **Observed Operational Caveats:**
  - `gemini-4-hydrogen` runs adaptive thinking by default, consuming `~94–107` `thoughts_token_count` tokens against `max_output_tokens`; very low output caps (`64`–`256`) caused thinking-budget starvation / empty responses, and Google upstream intermittently returned transient `503` high-demand / `504 DEADLINE_EXCEEDED` responses. Supporting optional `thinking_level="low"` (`max_output_tokens=512` for smoke checks) + `ReliableAIExecutor` transient retries resolved this reliably.
  - Live `61s+` wall-clock expired lease reaping is omitted from the automated `run-all-tests.ps1 -IncludeLiveE2E` regression suite to respect the `600s` overall execution budget; lease reaping is directly verified via `verify_milestone_4_1.sql` Part B (`ROLLBACK`) and mocked async unit tests (`test_ai_infrastructure.py`).
