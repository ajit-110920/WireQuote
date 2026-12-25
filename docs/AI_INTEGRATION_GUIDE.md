# WireQuote — AI Integration & Operations Guide

## Architecture Summary

All AI and intelligent automation modules sit behind strict FastAPI JWT + tenant RBAC boundaries and PostgreSQL RLS (`0001`–`0025`). **No `service_role` keys are used**, and every workflow remains functional in deterministic fallback mode when `AI_ENABLED=false` or when Gemini is unavailable.

### Key Backend Modules
- **AI Infrastructure (`backend/app/services/ai/`):** `GeminiAIProvider` (`google-genai`), `ReliableAIExecutor` (retries, backoff, `Retry-After`, atomic token reservations, isolated HMAC usage attestation).
- **Historical Intelligence (`0016`–`0021`):** Private `historical-documents` bucket, standalone [worker.py](file:///e:/WireQuote/backend/worker.py), hybrid RRF retrieval (`hybrid_search_historical_chunks`), stale chunk invalidation.
- **Catalogue Matching (`0022`):** [matcher.py](file:///e:/WireQuote/backend/app/services/catalogue_matching/matcher.py) with electrical spec guards (`sq mm`, `A`, `MCB/MCCB`, `Cu/Al`, phase, wattage) and cost-free retrieval.
- **NL Quotation Builder (`0023`):** [parser.py](file:///e:/WireQuote/backend/app/services/nl_quotation/parser.py) & [builder.py](file:///e:/WireQuote/backend/app/services/nl_quotation/builder.py) with `save_quotation_draft_idempotent`.
- **Rate Suggestions (`0024`):** [engine.py](file:///e:/WireQuote/backend/app/services/rate_suggestions/engine.py) & [normalizer.py](file:///e:/WireQuote/backend/app/services/rate_suggestions/normalizer.py) — zero-AI weighted median + MAD outlier downweighting + owner/admin-only profitability.
- **Conversational Assistant (`0025`):** [dispatcher.py](file:///e:/WireQuote/backend/app/services/assistant/dispatcher.py), [executor.py](file:///e:/WireQuote/backend/app/services/assistant/executor.py), [orchestrator.py](file:///e:/WireQuote/backend/app/services/assistant/orchestrator.py) — single-transaction `execute_assistant_proposal_atomic` RPC preserving confidential `quotation_internal_notes.notes`.

### Environment Variables (Never Commit `.env` Files)
- `AI_ENABLED`: `true` or `false` (deterministic fallback when `false`).
- `GEMINI_API_KEY`: Backend-only Gemini API key.
- `AI_GENERATION_MODEL` / `AI_EMBEDDING_MODEL`: Configured model IDs.
- `AI_USAGE_SIGNING_SECRET`: Dedicated HMAC secret isolated from quotation document signing keys.
- `WORKER_SUPABASE_*`: Dedicated zero-membership worker account credentials.

### Running Tests Safely
- **Offline regression (zero paid calls, zero remote DB):** `.\scripts\run-all-tests.ps1`
- **PG16 + `pgvector` Docker migration chain (`0001`–`0025`):** `.\scripts\verify-migrations-pg16.ps1`
- **Opt-in capped Gemini evaluation (requires explicit approval):** `$env:RUN_LIVE_AI_EVAL='true'; pytest backend/tests/test_phase4_final_evaluation.py -m live_ai`

### Known Remaining Limitations (Phase 4 Closeout)
- **Real scanned PDF OCR verification pending:** `tesseract` / `pytesseract` (`eng`/`hin`/`mar` traineddata) are not installed on the current Windows host; digital PDF/DOCX parsing is verified.
- **Corrected compound Gemini schema verified offline only:** `_StructuredProposedAction` (`proposed_actions`) in [orchestrator.py](file:///e:/WireQuote/backend/app/services/assistant/orchestrator.py) is verified via contract-compatible offline mocks; live Gemini multi-action emission remains unverified pending future approved evaluation.
- **Real contractor acceptance testing pending:** End-to-end verification currently uses synthetic electrical contractor data and E2E accounts.
- **AI latency optimization opportunities:** Live `gemini-4-hydrogen` structured generation latency ranged `2.57s–18.86s` (`thinking_level="low"`).
- **Actual Gemini pricing remains unverified:** Cost per 1M tokens for `gemini-4-hydrogen` and `gemini-embedding-001` is unverified and intentionally omitted from estimates.
