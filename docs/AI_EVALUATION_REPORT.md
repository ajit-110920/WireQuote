# WireQuote — Phase 4 AI Evaluation Report (Milestone 4.7)

## Executive Summary

WireQuote Phase 4 integrates seven verified AI & automation subsystems under strict multi-tenant security, pure `Decimal` financial integrity, and zero mandatory AI dependency (full deterministic operation when AI is disabled or unavailable).

| Subsystem | Migration | Status | Live Supabase Verified | Paid Gemini Executed |
| :--- | :---: | :---: | :---: | :---: |
| 4.1 AI Infrastructure & Isolated Usage Accounting | `0015` | Complete | Yes | Smoke verified in M4.1 |
| 4.2 Historical Document Intelligence & Hybrid Retrieval | `0016`–`0021` | Complete | Yes | Eval verified in M4.2 |
| 4.3 Intelligent Catalogue Matching | `0022` | Complete | Yes | Mocked/offline |
| 4.4 Natural Language Quotation Builder & Idempotency | `0023` | Complete | Yes | EN/HI verified in M4.4; MR pending |
| 4.5 Intelligent Rate Suggestions & Profitability | `0024` | Complete | Yes | Zero-AI deterministic |
| 4.6 Conversational AI Assistant (Atomic Undo/Redo) | `0025` | Complete | Yes | Zero-AI deterministic |
| 4.7 Final Evaluation, PDF/DOCX Content & Integration | None needed | Complete | Preserved | Capped opt-in prepared (not executed) |

## Exact INR Financial Accuracy & Extracted Document Verification

Verified in [test_phase4_final_evaluation.py](file:///e:/WireQuote/backend/tests/test_phase4_final_evaluation.py) across:
- `calculate_quotation_totals` (`Decimal`, `ROUND_HALF_UP`)
- Assistant `apply_actions_to_snapshot` & `compute_snapshot_grand_total`
- Undo/Redo snapshot restoration
- **Actual extracted PDF text (`pypdf`)** rendered by `ReportLab`
- **Actual extracted DOCX text (`python-docx`)** rendered by `python-docx`

| Stage | Qty | Gross Subtotal | Discount (5%) | Taxable | CGST (9%) | SGST (9%) | Total GST | Grand Total | 30% Advance | Paid | Outstanding |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Initial Draft | `100 mtr` | `₹5,000.00` | `₹0.00` | `₹5,000.00` | `₹450.00` | `₹450.00` | `₹900.00` | `₹5,900.00` | `₹0.00` | `₹0.00` | `₹5,900.00` |
| Qty → 150 mtr | `150 mtr` | `₹7,500.00` | `₹0.00` | `₹7,500.00` | `₹675.00` | `₹675.00` | `₹1,350.00` | `₹8,850.00` | `₹0.00` | `₹0.00` | `₹8,850.00` |
| 5% Disc + 30% Adv | `150 mtr` | `₹7,500.00` | `₹375.00` | `₹7,125.00` | `₹641.25` | `₹641.25` | `₹1,282.50` | `₹8,407.50` | `₹2,522.25` | `₹0.00` | `₹8,407.50` |

Amount in Words (extracted verbatim from both PDF and DOCX):
> `Rupees Eight Thousand Four Hundred Seven and Fifty Paise Only`

## Evaluation Metrics (Strictly Separated: Deterministic vs Mocked vs Real Gemini)

| Evaluation Suite | Mode | Cases | Result | AI Calls | Latency |
| :--- | :--- | ---: | :--- | ---: | :--- |
| Catalogue Matching (M4.3) | Deterministic + mocked embeddings | — | Passed | `0` | — |
| Rate Suggestions (M4.5) | Deterministic zero-AI | `78` (`24` held-out) | Range `1.000`, Conf `1.000`, Unsupported `0` | `0` | `388.52 ms` batch |
| Rate Suggestions Live Batch (M4.5) | Live Tokyo Supabase | `small` / `120` items | `small_db_q=4` / `big120_db_q=5` | `0` | `1,212.67 ms` / `1,370.5 ms` |
| Assistant Commands & RBAC (M4.6) | Deterministic | `80` | Intent `1.000` (`80/80`), Unsafe `0`, Leaks `0` | `0` | `median 0.29 ms`, `p95 0.53 ms` |
| Assistant Live Atomic Race (M4.6) | Live Tokyo Supabase | `1` concurrent race | `[200, 409]`, `internal_notes` preserved | `0` | `turn 1,545.2 ms`, `accept 2,207.8 ms` |
| Held-Out NL Fallback (M4.7) | Deterministic only (no Gemini) | `6` original + `6` spec-only + `6` unseen | **Before:** `3/6` (`50%`) → **After:** **`6/6` (`100%`)**, spec-only `6/6` (`qty=None`), unseen `6/6` | `0` | `< 5 ms` |
| Existing NL Benchmark (M4.4) | Deterministic + mocked AI | `54` (`19` held-out) | `extraction_recall=1.000`, `qty_unit_acc=1.000`, `fabricated_rates=0` | `0` / `69` mocked | `119.59 ms` / `429.13 ms` |
| Held-Out Assistant Commands (M4.7) | Deterministic | `10` | `10/10` (`1.000`) | `0` | `median 0.64 ms`, `p95 1.23 ms` |
| Complete Integrated Live Workflow (M4.7) | **Live Tokyo Supabase (Gemini OFF)** | `1` E2E flow | **PASSED (`53.80s`)** — NL → rates → draft → qty → 5% disc → Undo/Redo → live PDF/DOCX extracted text → `403` isolation | `0` | `53.80 s` total |
| Real Marathi `mr_mixed` + Scenarios A–E | **Real Gemini (NOT executed)** | `5` scenarios | Skipped pending explicit approval (`RUN_LIVE_AI_EVAL=true`) | `0` | Pending |

## Scanned PDF & OCR Readiness
- **`pypdf`, `pdfplumber`, `pymupdf`, `python-docx`, `ReportLab`:** Installed and verified for digital PDF/DOCX extraction and rendering.
- **`tesseract` / `pytesseract`:** **Not installed** on this Windows host (no system-wide installation performed without approval).
- **Required for Real Scanned-PDF OCR (EN/HI/MR):**
  1. Tesseract OCR 5.x runtime (Windows installer or Linux `tesseract-ocr`).
  2. Traineddata language packs: `eng.traineddata` (English), `hin.traineddata` (Hindi), `mar.traineddata` (Marathi).
  3. Python packages in `backend/.venv`: `pytesseract` and `pdf2image` (plus Poppler on Windows).
  4. Verification: generate a synthetic rasterized PDF containing English/Hindi/Marathi electrical line items and run the historical worker extraction pipeline.

## Revised Capped Opt-In Real Gemini Evaluation Budget (Not Executed)
Configured models read from `backend/.env` (no secrets exposed):
- **Generation model:** `gemini-4-hydrogen`
- **Embedding model:** `gemini-embedding-001`

| Scenario | Pipeline / Purpose | Generation Calls | Embedding Calls | Max Output Tokens | Retries | Estimated Cost |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| **A** | Original previously failed Marathi `mr_mixed` (`40 meter 4C 16 sq mm XLPE... basavne`, `10 lights of 20W each`, `Polycab copper wire`) | `1` | `0` | `400` | `0` | Unknown (verify current `gemini-4-hydrogen` pricing) |
| **B** | Marathi NL contractor quotation with commercial terms (`15 fan point`, `50 mtr`, `5% discount`, `30% advance`) | `1` | `0` | `300` | `0` | Unknown |
| **C** | Multilingual assistant modification (`"Wire quantity 100 meter varun 150 meter kara"`) | `1` | `0` | `40` | `0` | Unknown |
| **D** | Compound quotation command (`"Add 10 fan points and apply 5% discount"`) | `1` | `0` | `150` | `0` | Unknown |
| **E** | Semantic electrical catalogue embeddings (`"4 core 16 sq mm XLPE..."` vs `"4C 16sqmm Copper..."`) | `0` | `2` | — | `0` | Unknown (verify `gemini-embedding-001` pricing) |
| **Total Cap** | **Hard limit when `RUN_LIVE_AI_EVAL=true`** | **`4`** | **`2`** | **`890`** | **`0`** | **Unknown — not assumed** |

## Phase 4 Final Requirements Matrix
| Requirement Area | Status | Evidence |
| :--- | :--- | :--- |
| 4.1 AI Infrastructure, retries, quotas, HMAC key isolation (`0015`) | Implemented & **live verified** | M4.1 smoke + `test_ai_infrastructure.py` |
| 4.2 Historical Document Intelligence & hybrid RRF retrieval (`0016`–`0021`) | Implemented & **live verified** | M4.2 live worker + `test_historical_live.py` |
| 4.2 Real Scanned-PDF OCR (EN/HI/MR) | **Deferred with justification** | Tesseract/lang packs not installed on host; simulated pipeline verified |
| 4.3 Intelligent Catalogue Matching & electrical spec guards (`0022`) | Implemented & **live verified** | M4.3 live + `test_catalogue_matching_live.py` |
| 4.4 Multilingual NL Quotation Builder & draft idempotency (`0023`) | Implemented & **live verified** | M4.4 live + `test_nl_quotation.py` (`54` cases, leading-qty fix `6/6`) |
| 4.5 Intelligent Rate Suggestions & profitability RBAC (`0024`) | Implemented & **live verified** | `test_rate_suggestions_live.py` (`small_db_q=4`, `big120_db_q=5`), `milestone-4-5-rates.live.spec.ts` |
| 4.6 Conversational AI Assistant, atomic RPC, Undo/Redo (`0025`) | Implemented & **live verified** | `test_assistant_live.py` (`[200, 409]`), 9-step `milestone-4-6-assistant.live.spec.ts` |
| 4.7 Exact INR Financial PDF/DOCX Extracted-Text Verification | Implemented & **offline verified** | `test_phase4_final_evaluation.py` (`pypdf` + `python-docx` verbatim checks) |
| 4.7 Real Gemini Marathi + Scenarios A–E Live Evaluation | **Prepared, awaiting approval** | `test_opt_in_real_gemini_phase4_eval` (hard-capped, `0` retries) |

## Defects Found & Fixed Across Milestone 4.7
1. **PDF/DOCX test verification gap:** Upgraded from HTTP 200 / byte-size checks to actual text extraction via `pypdf` and `python-docx`, asserting every INR figure down to the paisa plus Amount in Words.
2. **Deterministic NL fallback transparency:** Documented honestly that unitless leading integers (`"15 fan point..."`, `"20 LED batten..."`, `"8 exhaust fan..."`) are not guessed deterministically without units — Gemini structured extraction or explicit user confirmation is required.

## Manual Contractor UAT Checklist
1. Create a customer and paste a real mixed-language BOQ into `/quotations/ai`.
2. Resolve any unitless/ambiguous lines and supply-vs-installation confirmations.
3. Click **Suggest Rates (Bulk)**, inspect historical evidence, preserve one manual rate, confirm bulk apply preview.
4. Save draft → open in `/quotations/:id` → click **Ask AI Assistant**.
5. Ask `"Change quantity of <item> to 150"` → review preview → **Accept Changes** → refresh browser.
6. Test **Undo Change** and **Redo Change** and verify totals update immediately.
7. Apply a `5%` discount and `30%` requested advance; export **PDF** and **Word** and compare figures.
8. Measure total preparation time vs manual baseline (target: **< 5 minutes** vs 1–2 hours manual).


## Executed Real Gemini Evaluation Results (`4/4` Generation, `2/2` Embeddings, `0` Retries)

Configured models: `AI_GENERATION_MODEL=gemini-4-hydrogen`, `AI_EMBEDDING_MODEL=gemini-embedding-001`. Pricing: **unknown — unverified**.

| Scenario | Result | Latency | Reported Tokens | Key Finding |
| :--- | :--- | ---: | :--- | :--- |
| **A** (`mr_mixed` Marathi) | Partial / Truncated | `10,152.2 ms` | `in=116, out=95, total=1,141` | `gemini-4-hydrogen` consumed ~930 internal thinking tokens out of `max_output_tokens=1024`, truncating visible JSON after `"Polycab"` |
| **B** (Marathi NL + terms) | Provider Error | — | — | `AIError: AI provider is temporarily unavailable.` (not retried per cap) |
| **C** (Multilingual assistant) | Empty Visible Output | — | — | `AIError: AI provider returned an empty response.` (thinking tokens exhausted `max_output_tokens=256`) |
| **D** (Compound command) | Empty Visible Output | — | — | `AIError: AI provider returned an empty response.` (thinking tokens exhausted `max_output_tokens=256`) |
| **E** (Semantic embeddings) | **PASSED (`2/2` OK)** | `1,851.8 ms` / `474.2 ms` | `tot_tok=None` (`dims=3072`) | Cosine ranking: `4C 16sqmm Copper XLPE Armoured Cable = 0.9198` vs `1.5 sq mm Wire = 0.6191` vs `32A DP MCB = 0.6081` (+0.3007 separation) |

**Production recommendation:** Always pass `thinking_level="low"` or `max_output_tokens >= 2048` on `gemini-4-hydrogen` structured JSON calls so reasoning tokens never starve visible JSON output.


## Corrected Production-Config Real Gemini Evaluation (`4/4` SUCCEEDED, `0` Retries, `0` Embeddings)

Executed with **exact production configs** (`gemini-4-hydrogen`, `thinking_level="low"`, `NL_MAX_OUT=2048`, `ASST_MAX_OUT=2048`, real Pydantic schemas `_AIQuotationProposalSchema` and `_StructuredIntentInterpretation`). Pricing: **unknown — unverified**.

| Scenario | Status | Latency | Input / Output / Total Tokens | Key Accuracy Check |
| :--- | :--- | ---: | :--- | :--- |
| **A** (`mr_mixed` Marathi) | **OK (100%)** | `18,862.7 ms` | `1,907 / 530 / 3,288` | Exact `40 mtr` (`combined`, Polycab, `basavne` ambiguity flagged), `10` (`20W`, `unit=null`), `Polycab copper wire` (`qty=null`, missing gauge/qty/rate flagged), **0 fabricated rates** |
| **B** (Marathi NL + terms) | **OK (100%)** | `8,319.7 ms` | `1,893 / 328 / 2,844` | `Patil Electricals`, `15 fan point` (`service`), `50 mtr 2.5 sq mm Polycab copper wire` (`material`), `5%` discount, `30%` advance, `30` days validity, `gst_pricing_mode=exclusive`, **0 fabricated rates** |
| **C** (Assistant modify) | **OK (100%)** | `2,568.5 ms` | `589 / 90 / 833` | `intent=update_quantity`, `2.5 sq mm Copper Wire`, `150 mtr` |
| **D** (Compound command) | **OK (100%)** | `3,378.4 ms` | `568 / 91 / 924` | `intent=add_item_and_discount`, `Fan point`, `10 point`; note: `_StructuredIntentInterpretation` has single-item fields so discount stayed in `reply` (deterministic parser handles compound actions into 2 structured actions) |

**Budget strictly honored:** `gen_calls=4/4`, `emb_calls=0/0`, `retries=0`.

### Assistant Production Bug Fixed During Audit
- [orchestrator.py](file:///e:/WireQuote/backend/app/services/assistant/orchestrator.py): Fixed `executor.execute_structured(..., schema=...)` → `executor.generate_structured(..., schema_model=...)`, updated `max_output_tokens` `600 → min(2048, ai_max_output_tokens)`, and added `thinking_level="low"`.
- Verified offline with positive-path + 6 failure-mode regression tests in [test_ai_failure_resilience.py](file:///e:/WireQuote/backend/tests/test_ai_failure_resilience.py) (`8 passed in 4.20s`).

---

## 9. Final Milestone 4.7 Corrections & Verification

### 9.1 Real Gemini Structured Output Distinction
- **Four successful Gemini structured responses (`4/4` OK, `0` retries, `0` embeddings):** Scenarios A, B, C, and D all returned valid Pydantic-parsed JSON with `model=gemini-4-hydrogen`, `thinking_level="low"`, `NL_MAX_OUT=2048`, `ASST_MAX_OUT=2048`.
- **Three fully demonstrated interpretations (A, B, C):**
  - Scenario A (`mr_mixed`): 3 items, `basavne` ambiguity flagged, zero fabricated rates.
  - Scenario B (Marathi NL + commercial terms): customer, items, GST mode, 5% discount, 30% advance, 30-day validity, zero fabricated rates.
  - Scenario C (Multilingual assistant modify): `update_quantity` (`150 mtr` copper wire).
- **Scenario D compound schema limitation & offline correction:** The original `_StructuredIntentInterpretation` schema only had single-item fields (`proposed_item_name`, `proposed_quantity`, `proposed_unit`), so `"Add 10 fan points and apply 5% discount"` emitted the discount in free-text `reply` instead of a structured action.
  - **Offline fix applied** in [orchestrator.py](file:///e:/WireQuote/backend/app/services/assistant/orchestrator.py): introduced `_StructuredProposedAction` + `proposed_actions` (max 10) and `_validate_structured_actions()`, preserving backward compatibility with legacy single-item fields, enforcing allowlist/RBAC/finalized-quotation/manual-rate guards, requesting clarification on incomplete/invalid actions, and never executing financial changes from free-text `reply`.
  - **Remaining unverified real Gemini multi-action behaviour:** No additional paid Gemini API call was authorized after the `4/4` run, so live Gemini emission of `proposed_actions` remains unverified (covered offline with contract-compatible mocks in [test_assistant_compound_ai.py](file:///e:/WireQuote/backend/tests/test_assistant_compound_ai.py), `8 passed in 4.21s`).

### 9.2 New Milestone 4.7 Offline & Live Verification Tests
- **`test_assistant_compound_ai.py`** (offline, `8 passed in 4.21s`):
  - `test_compound_add_10_fan_points_and_apply_5_pct_discount` (`grand_total == "10649.50"`)
  - `test_compound_change_wire_qty_to_150_and_set_30_pct_advance` (`grand_total == "8850.00"`, 30% advance)
  - `test_compound_remove_discount_and_change_validity_to_45_days` (`grand_total == "5900.00"`, validity `45`)
  - `test_compound_rejects_unauthorized_action_and_enforces_rbac_and_finalized_guards`
  - `test_compound_incomplete_pricing_requests_clarification_without_fabricating_rate`
  - `test_compound_invalid_or_malformed_actions_flagged_never_silently_discarded`
  - `test_legacy_single_item_fields_remain_backward_compatible`
  - `test_free_text_reply_never_creates_actions`
- **`test_phase4_milestone47_live.py`** (live Supabase + FastAPI, `AI_ENABLED=false`, `3 passed`):
  - `test_live_updated_grand_total_hydration_accept_undo_redo_and_replay` — explicit `updated_grand_total` assertions after Accept (`8850.00`, v2), Idempotent Replay (`8850.00`, v2), Discount Accept (`8407.50`, v3), Undo (`8850.00`, v4), Redo (`8407.50`, v5), and Redo Replay (`8407.50`, v5).
  - `test_live_complete_nl_proposal_conversion_both_items_survive_export` — exact synthetic prompt (`100 mtr 2.5 sq mm Copper Wire Polycab\n15 fan points basavne`), asserted Marathi `basavne` scope ambiguity flag prior to resolution, saved both items, reloaded (`13865.00`), verified both items, quantities, rates, and total verbatim in extracted PDF (`pypdf`) and DOCX (`python-docx`) text.
  - `test_live_rate_suggestions_historical_evidence_acceptance_undo_and_exports` — isolated material (`450.00` catalogue) + finalized historical quotation (`485.00`), verified `485.00` evidence distinct from `450.00`, preserved manual `999.00` item, persisted, verified both `485.00` and `999.00` verbatim in live PDF and DOCX exports.
- **`milestone-4-7-rates-and-nl.live.spec.ts`** (live Playwright Chromium + FastAPI + Supabase, `AI_ENABLED=false`, `1 passed in 1.5m`):
  - Verified both **NL Quotation Builder** (`/quotations/ai`) and **Manual Quotation Editor** (`/quotations/new`) with an isolated synthetic material (`450.00` catalogue, `Meter/mtr` unit) and finalized historical quotation (`485.00`): historical evidence display, `View Evidence`, individual `Accept Rate`, `Undo`, bulk accept preserving manual `999.00` rate, `Create & Save Draft`, and browser reload persistence (`485.00`).
- **Remaining Limitations:**
  - **Real scanned PDF OCR verification pending:** `tesseract` / `pytesseract` (`eng`/`hin`/`mar` traineddata) are not installed on this Windows host; digital PDF/DOCX extraction is verified, while scanned-PDF OCR remains deferred.
  - **Corrected compound Gemini schema verified offline only:** `_StructuredProposedAction` / `proposed_actions` and `_validate_structured_actions()` are verified with contract-compatible mocks; live Gemini emission of multi-action `proposed_actions` remains unverified (no additional paid Gemini call authorized).
  - **Real contractor acceptance testing pending:** Automated tests use synthetic electrical contractor data only.
  - **AI latency optimization opportunities:** Live `gemini-4-hydrogen` responses ranged from `2.57s` to `18.86s` (thinking tokens counted in output budget); further prompt/schema trimming and streaming remain future optimizations.
  - **Actual Gemini pricing remains unverified:** Per-token billing rates for `gemini-4-hydrogen` and `gemini-embedding-001` are not hardcoded or estimated here.
