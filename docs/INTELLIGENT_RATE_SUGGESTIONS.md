# WireQuote — Intelligent Rate Suggestions (Milestone 4.5)

## Overview

The Intelligent Rate Suggestions engine helps electrical contractors determine defensible, company-specific selling rates using their own eligible historical quotations, approved historical document extractions, and active catalogue selling prices — **with zero external AI calls** and complete contractor control over final prices.

## Architecture

- **Additive Migration (`0024_rate_suggestions_feedback.sql`):**
  - `public.company_rate_settings`: Optional admin-only `target_gross_margin_pct` (nullable — never fabricated) and `stale_evidence_days` (default `365`). RLS `SELECT` restricted to `is_company_admin(company_id)`.
  - `public.rate_suggestion_feedback`: Logs user decisions (`accepted`, `modified`, `dismissed`, `manual`) via `record_rate_suggestion_feedback` RPC. **Never queried as rate evidence**, preventing recommendation feedback loops.
  - Performance indexes on `quotations (company_id, status, quotation_date DESC)` and `quotation_items (company_id, material_id, service_id)` for batched zero-N+1 retrieval.
- **Backend Engine (`backend/app/services/rate_suggestions/`):**
  - `normalizer.py`: Pure `Decimal` (`ROUND_HALF_UP`) financial normalization converting GST-inclusive lines to a common net GST-exclusive unit basis, preferring authoritative `line_taxable_amount / quantity` to prevent double deduction of item/quotation discounts or GST. Supports explicit safe unit conversions (`km` ↔ `mtr`, `cm` ↔ `mtr`, `ft` ↔ `mtr`, `pcs`/`unit`/`each` ↔ `nos`, `g`/`ton` ↔ `kg`) and rejects cross-dimension units (`Mtr` vs `Nos`). Separates `gross_margin_pct` (`(P - C) / P * 100`) from `markup_pct` (`(P - C) / C * 100`).
  - `engine.py`: Deterministic batch engine fetching active catalogue + costs (costs fetched **only** for `owner`/`admin`), eligible non-draft/non-rejected/latest-revision quotations (excluding `exclude_quotation_id`), and `approved` historical extraction items (deduplicated). Reuses Milestone 4.3 `extract_electrical_profile` & `compare_electrical_profiles` to reject incompatible ratings (`1.5` vs `2.5 sq mm`, `4C 16` vs `4C 25`, `Cu` vs `Al`, `20W` vs `40W`, `32A` vs `63A`, `MCB` vs `MCCB`, voltage/poles, conductor-unspecified mismatches, supply-only vs labour-only, material-only vs combined).
- **API Routes (`backend/app/api/routes/rate_suggestions.py`):**
  - `POST /api/v1/rates/suggest` (`require_quotation_editor`)
  - `POST /api/v1/rates/feedback` (`require_quotation_editor`)
  - `GET /api/v1/rates/settings` & `PATCH /api/v1/rates/settings` (`require_company_admin`)
- **Frontend UI:** Reusable [RateSuggestionPanel.tsx](file:///e:/WireQuote/frontend/src/components/quotations/RateSuggestionPanel.tsx) integrated into both [NLQuotationBuilderPage.tsx](file:///e:/WireQuote/frontend/src/pages/NLQuotationBuilderPage.tsx) and [QuotationEditorPage.tsx](file:///e:/WireQuote/frontend/src/pages/QuotationEditorPage.tsx) with per-item/bulk suggest, **Accept Rate**, **Undo**, **Dismiss**, expandable **View Evidence**, compact SVG trend sparkline, and owner/admin-only profitability & below-cost warning banner.

## Statistical Algorithm & Weighting

1. **Status reliability weight:** `accepted_quotation = 1.00`, `sent/issued_quotation = 0.65`, `approved_historical_doc = 0.50` (document approval verifies extraction quality, not customer acceptance).
2. **Recency weight:** 180-day half-life exponential decay `0.5 ** (age_days / 180)`, clamped to `[0.15, 1.0]`.
3. **Quantity-scale weight:** `1.0` within `0.5x–2.0x` requested qty, `0.8` within `0.2x–5.0x`, `0.6` otherwise.
4. **MAD Outlier Detection:** When `n >= 4`, points outside `median ± 3.5 × MAD` (or `>2.5x` / `<0.4x` when `MAD = 0`) are flagged and downweighted to `0.15x`.
5. **Estimator:** Weighted median (robust to extreme outliers and skewed small samples), never blind arithmetic averaging.
6. **Confidence categories (zero fake percentages):**
   - `high`: `>= 3` fresh points, `>= 2` high-similarity fresh points, `>= 1` accepted quotation, non-outlier spread `<= 60%` of median.
   - `medium`: `>= 2` fresh points with spread `<= 60%`, or `>= 1` fresh accepted quotation.
   - `low`: limited/stale/dispersed evidence or catalogue-only fallback.
   - `insufficient_evidence`: zero compatible evidence & no catalogue price (requests manual rate; never invents a price).

## Cost Confidentiality

- `purchase_price` and `cost_price` are queried only when `tenant.role in {"owner", "admin"}`.
- `profitability` is strictly `null` for `estimator` and `viewer` roles.
- No customer PII is read from `quotations` or `historical_documents` for evidence explanations.
- Zero company rates or costs are sent to external AI providers.

## 78-Case Independent Synthetic Evaluation Benchmark (`test_rate_suggestions.py`)

| Cases | Held-Out | Range Accuracy | Confidence Calibration | Unsupported Recommendations | DB Queries (Batch) | AI Calls | Latency (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 78 | 24 | `1.000` | `1.000` | `0` | `4` | `0` | `388.52` |

Large BOQ check (`120` items): `db_queries_executed <= 5`, `ai_requests_made = 0`.

## Live Supabase Verification & Performance (`0024` Applied Remotely)

- **Docker PG16 + `pgvector`:** All `24` migrations and `8` verification scripts passed (`1m01s`).
- **Complete Offline Regression (`.\scripts\run-all-tests.ps1`):** **224 passed, 0 failed, 0 skipped** (`143` offline pytest, `0` oxlint warnings/errors, `60` Vitest, clean build `2.64s`, `21` mocked Playwright).
- **Final Focused E2E Verification (`milestone-4-5-rates.mocked.spec.ts`):** **1 passed (`13.3s`, `31.0s` total)** — verified bulk-accept confirmation + financial impact preview preserving manual rates (`999.00`) alongside manual quotation builder (`/quotations/new`) suggest/accept/dismiss.
- **Live Supabase Backend (`test_rate_suggestions_live.py`):** **1 passed (`28.61s`)** — real Tokyo Supabase batch measurements: `small_db_q=4` (`1,212.67 ms`) vs `big120_db_q=5` (`1,370.5 ms`), `ai_requests_made=0`.
- **Live Playwright E2E (`milestone-4-5-rates.live.spec.ts`):** **1 passed (`23.5s`)**.

## Known Limitations

- Regional/market pricing indices and inflation adjustments are intentionally not assumed without verified company configuration.
- Existing unchanged live backend/Playwright suites from Milestones 2.5–4.4 were preserved rather than redundantly re-run.
