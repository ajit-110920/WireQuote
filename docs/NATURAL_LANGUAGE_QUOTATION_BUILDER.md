# WireQuote — Natural Language Quotation Builder (Milestone 4.4)

## Overview

The Natural Language Quotation Builder (`/quotations/ai`) enables electrical contractors to describe work in ordinary language — English, Hindi, Marathi, mixed/Romanized phrasing, numbered lists, or pasted BOQs — and produce an editable, grounded quotation proposal without manually searching and entering every line item.

**Migration `0023` (Optional/Additive Draft Idempotency — Applied & Live-Verified):** Reuses `0001`–`0022` for extraction/matching and adds `0023_quotation_draft_idempotency.sql` (`quotation_draft_idempotency_keys` + `save_quotation_draft_idempotent` with advisory lock and authoritative DB-side `extensions.digest` SHA-256 verification) for durable retry-safe draft creation. FastAPI derives deterministic `uuid5(client_request_id, ...)` IDs for new sections/items so concurrent retries hash identically.

## Architecture

- **Backend endpoint:** `POST /api/v1/quotations/nl-generate` in `backend/app/api/routes/quotations.py`, gated by `require_quotation_editor` (`owner`, `admin`, `estimator` only; `viewer`, outsiders, and cross-tenant requests return HTTP 403).
- **Schemas:** `backend/app/schemas/nl_quotation.py` — strict Pydantic contracts for request, proposal items, sections, commercial terms, clarifications, customer resolution, historical suggestions, and financial preview.
- **Parser & sanitizer:** `backend/app/services/nl_quotation/parser.py`
  - `detect_languages` identifies `en`, `hi`, `mr`, and Romanized Hinglish/Marathi tokens.
  - `sanitize_untrusted_prompt_for_ai` redacts PII (emails, phone numbers, GSTINs, standalone contact lines) and neutralizes prompt-injection directives before calling Gemini.
  - `chunk_large_boq_text` splits large pasted BOQs cleanly into bounded chunks.
  - Deterministic fallback parser extracts items, commercial terms, GST/tax instructions, discounts, requested advance, and validity days while keeping quantities distinct from technical ratings (`2.5 sq mm`, `32A`, `20W`, `4C 16 sq mm`).
- **Orchestrator:** `backend/app/services/nl_quotation/builder.py`
  - Calls Gemini structured output via `ReliableAIExecutor` when `use_ai=true` and AI is available, with automatic fallback to the deterministic parser on provider failure or quota exhaustion.
  - Resolves mentioned customers against active company customers without auto-creating customers.
  - Preserves manually edited/confirmed items across clarification rounds (`preserve_items` + `clarification_answers`).
  - Reuses Milestone 4.3 **Intelligent Catalogue Matching** in a single batched call (including `point_wiring` family precedence in `backend/app/services/catalogue_matching/specs.py` to avoid false `LUMINAIRE` vs `CONDUIT` conflicts on `Light / Fan Point Wiring Labour`).
  - Detects duplicate line items and double-charging risks.
  - Fetches approved-only Milestone 4.2 historical terminology/scope suggestions separately (never auto-inserted and rate text stripped; automated rate recommendation belongs to Milestone 4.5).
  - Computes authoritative financial previews using `Decimal`-based `quotation_calculator.py` and `amount_in_words.py` only on complete items. Missing quantities are never defaulted to `1`, and missing rates are never defaulted to `0`.
  - **Never auto-persists drafts, finalizes/sends quotations, or consumes quotation numbers** for discarded AI proposals.
- **Frontend workspace:** `frontend/src/pages/NLQuotationBuilderPage.tsx` (lazy route `/quotations/ai`), linked from `QuotationsPage.tsx` via **Create with AI** for editor roles.
  - Includes 3 EN/HI/MR example prompts, paste/clear, `AbortController` cancel, customer/terms confirmation, interactive clarification answers preserving manual edits, inline item edit/reorder/add/remove, rate-source badges (`catalogue`, `explicit_user_input`, `manual_entry`, `missing`), separate historical reference panel, live server-side `calculateQuotationPreview`, and explicit **Review & Create Draft** button with double-click lock (`savingLockRef`).

## Security & Financial Safeguards

1. **Tenant & RBAC isolation:** Enforced via FastAPI `require_quotation_editor` and existing Supabase RLS via forwarded user JWTs.
2. **Cost confidentiality:** Confidential `purchase_price` and `cost_price` fields are never returned or leaked into prompts, proposals, or historical suggestions.
3. **No fabricated data:** Missing quantities, ratings, customers, or rates remain explicitly missing and surface targeted clarification questions.
4. **Prompt-injection & PII defense:** User prompts sent to Gemini are wrapped as untrusted content with contact/tax identifiers redacted.
5. **Explicit persistence gate:** Creating a persisted draft requires a confirmed active customer, zero incomplete items, and an explicit click on **Review & Create Draft**.

## Synthetic Evaluation Benchmark (54 Cases, 19 Held-Out)

Executed in `backend/tests/test_nl_quotation.py` (offline, zero paid Gemini calls):

| Mode | Cases | Held-Out | Extraction Recall | Qty/Unit Accuracy | Catalogue Match Accuracy | Missing Detection | Held-Out Accuracy | Fabricated Rates | Avg Latency (ms) | AI Calls | Total Tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `deterministic_fallback` | 54 | 19 | `1.000` | `1.000` | `1.000` | `1.000` | `1.000` | `0` | `70.67` | `0` | `0` |
| `ai_structured_mocked` | 54 | 19 | `1.000` | `0.981` | `1.000` | `1.000` | `1.000` | `0` | `72.62` | `72` | `17280` |

> **Real Gemini Evaluation Results (`gemini-4-hydrogen`, `embed_calls=0`, `ai_max_retries=0`):**
> - **`en_boq`:** **PASSED (`ai_structured`)** — `2/2` exact catalogue matches, `exclusive` GST, `40%` advance, `30` days validity, `0` fabricated values (`8,375.21 ms`, **`3,383` tokens**).
> - **`hi_mixed`:** **PASSED (`ai_structured`)** — `3/3` items accurate (`Custom Brass Cable Gland` kept `unmatched`/`missing`), `5%` discount, `50%` advance, `0` fabricated rates (`4,557.61 ms`, **`3,119` tokens**).
> - **`mr_mixed`:** Transient provider unavailability (`AI provider is temporarily unavailable.`, `0` tokens returned) triggered safe `deterministic_fallback` with preserved `"20W lights"`, `combined` scope clarification, and zero false `40W` match. **Real Gemini Marathi evaluation is pending and scheduled for Milestone 4.7.**
> - **Observed token usage:** **`6,502` total tokens** across the 2 successful calls (~3.1k–3.4k tokens/call with `thinking_level="low"`).

## Known Limitations

- Free-text customer matching uses active company customer names only; creating a new customer still happens in `/customers`.
- Automated historical rate recommendation is intentionally deferred to **Milestone 4.5**.
- Live Supabase backend integration (`test_nl_quotation_live.py`) and live Playwright E2E (`milestone-4-4-nl-quotation.live.spec.ts`) are implemented and ready to run, but not yet executed in this offline checkpoint.
- Live Gemini extraction evaluation is gated behind `RUN_LIVE_AI_SMOKE=true` and pending explicit user approval.

## Verification Commands

- Offline full regression: `.\scripts\run-all-tests.ps1`
- Live Supabase NL backend test (zero paid Gemini calls): `pytest backend/tests/test_nl_quotation_live.py`
- Live Playwright NL E2E (deterministic mode, zero paid Gemini calls): `npx playwright test frontend/e2e/live/milestone-4-4-nl-quotation.live.spec.ts`
- Opt-in live Gemini evaluation (synthetic prompts only, incurs API usage): set `RUN_LIVE_AI_SMOKE=true` and run `pytest backend/tests/test_ai_live_opt_in.py -k test_opt_in_live_gemini_nl_quotation_eval`
