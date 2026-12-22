# WireQuote Intelligent Catalogue Matching (Milestone 4.3)

## 1. Purpose & Separation of Concerns

Milestone 4.3 provides a reusable, electrical-domain-aware matching engine (`/api/v1/catalogue/match`, `/status`, `/reindex`) mapping contractor project requirements, BOQ descriptions, and line items to **existing company materials and labour/service catalogues**.

- **Authoritative Catalogue Truth:** Candidate items, units, GST rates, and selling prices come strictly from active rows in `public.materials` and `public.services`. AI output and historical quotes never fabricate catalogue items, modify selling prices, or execute SQL mutations.
- **Rate Suggestion Boundary:** Intelligent historical rate estimation remains deferred to Milestone 4.5. Approved historical evidence from Milestone 4.2 supports terminology disambiguation only, with rate/amount text stripped from excerpts.
- **Confidentiality Preserved:** `purchase_price` (`material_costs`) and `cost_price` (`service_costs`) are never queried, embedded, hashed, cached, logged, or returned by any matching path.

---

## 2. Deterministic-First + AI Hybrid Matching Pipeline

Requirements are processed through [matcher.py](file:///e:/WireQuote/backend/app/services/catalogue_matching/matcher.py) and [specs.py](file:///e:/WireQuote/backend/app/services/catalogue_matching/specs.py) in five deterministic-first stages:

1. **Stage 1 — Exact Catalogue & Model Code Matching:**
   - Case-insensitive / separator-normalized comparison against active `material_code`, `service_code`, and `model_number`.
   - Unambiguous active exact-code matches resolve with **0 Gemini API calls**.
   - Single-token hyphenated/slashed SKU lookups that match no active SKU (e.g., archived codes) fail closed as `unmatched` instead of drifting via semantic similarity on partial words.
2. **Stage 2 — Normalized Name, Synonym, Typo & Unit Matching:**
   - `normalize_catalogue_text` expands common contractor abbreviations (`cu` → `copper`, `al` → `aluminium`, `armd` → `armoured`, `lt` → `low_tension`, `ht` → `high_tension`, `db` → `distribution_board`, `sp`/`dp`/`tp`/`tpn`/`fp`, `mm²`/`mm2`/`sq. mm` → `sqmm`, `1ph`/`1Φ` ↔ `single-phase`, `3ph`/`3Φ` ↔ `three-phase`).
   - `_fuzzy_token_overlap` tolerates real contractor spelling mistakes (`"Armord"`, `"Cabl"`, `"Policab"`, `"Schineder"`) using normalized `SequenceMatcher` similarity (`>= 0.78`).
   - Query intent classifier (`classify_query_intent`) separates `material`, `service`, and `combined` (e.g., *"Supply and installation of ..."*) lines; combined intents automatically surface both material and companion labour/service candidates with `combined_notice`.
3. **Stage 3 — Eligible Approved Historical Terminology Support:**
   - Invokes Milestone 4.2 `hybrid_search_historical_chunks(..., review_statuses=['approved'], ...)` **strictly filtering `review_status = 'approved'`** (excluding `unreviewed`, `needs_correction`, `rejected`, and archived documents).
   - Strips monetary segments (`Unit Rate`, `Amount`) before attaching read-only `HistoricalSupportNote` citations.
4. **Stage 4 — Batched Gemini + `pgvector` Semantic Fallback (`0022`):**
   - Executed **only** for queries not already cleanly resolved by Stages 1–2, when `use_semantic=true` and platform + tenant AI quotas allow.
   - Active catalogue embeddings are synced lazily in batches using content hashing (`content_sha256` of non-cost catalogue fields) inside `public.catalogue_item_embeddings` (`extensions.vector(1536)` + HNSW cosine index).
   - All unresolved queries in a batch are embedded in a **single** `ReliableAIExecutor.generate_embeddings(..., task_type="RETRIEVAL_QUERY")` call and scored in a **single** batched PostgreSQL `search_catalogue_item_embeddings` HNSW RPC call (`0` N+1 queries).
5. **Stage 5 — Hybrid Scoring, Electrical Conflict Guardrails & Confidence Categorization:**
   - `vec_similarity` adds at most `+0.22` weight, strictly subordinate to electrical domain compatibility.

---

## 3. Electrical Specification Guardrails & Confidence Tiers

`extract_electrical_profile` + `compare_electrical_profiles` enforce hard incompatibility checks across:
- Cross-section (`1.5 sq mm` vs `2.5 sq mm`, `16 sq mm` vs `25 sq mm`)
- Core count (`3C` vs `4C`)
- Current rating (`32A` vs `63A`)
- Device family (`MCB` vs `MCCB` vs `RCCB` vs `RCBO` vs `ACB` vs `VCB` vs `Cable` vs `Conduit` vs `Luminaire` vs `Panel` vs `DB` vs `Earthing`) — prioritizing luminaires (`LED`, `Panel Light`) before switchgear `Panel`.
- Conductor material (`Copper` vs `Aluminium`)
- Phase (`Single-phase` vs `Three-phase`), Poles (`1P`/`2P`/`3P`/`4P`/`TPN`), Voltage (`1.1kV` vs `11kV`), Breaking capacity (`kA`), Armouring (`Armoured` vs `Unarmoured`), Curve (`B`/`C`/`D`), Brand, and Model tokens.

**Confidence & Decision Rules:**
- **Technical Electrical Mismatch:** Candidates failing physical/electrical compatibility are capped (`<= 0.54`, `low` confidence). If the top candidate has an explicit electrical conflict, the line is marked **`unmatched`** (`primary_candidate = null`, `requires_confirmation = true`) with conflicting-spec warnings and nearest candidates surfaced only under `alternatives`.
- **Ambiguous (`requires_confirmation = true`):** Triggered by close scores (`top1 - top2 < 0.08`, e.g., Schneider vs Havells 32A SP MCB), score `< 0.80`, unit mismatch (`Nos` vs `Mtr`), brand substitution conflict, or `combined` material+labour intent.
- **High Confidence (`matched`, `requires_confirmation = false`):** Score `>= 0.80`, zero hard conflicts, compatible unit, and unambiguous margin over runner-up.
- **Unit Compatibility:** Exact aliases (`meters` ↔ `Mtr`), compatible linear aliases (`Rmt` ↔ `Mtr` with conversion note), or incompatible unit downgrade (`Nos` vs `Mtr` capped to `medium` + warning).

---

## 4. Database Caching & Stale-Match Invalidation (`0022_catalogue_matching.sql`)

- **`public.catalogue_item_embeddings`:** Company-scoped `SELECT`-only RLS table storing `1536`-dim L2-normalized vectors (`gemini-embedding-001:d1536:l2:v1`), HNSW index (`vector_cosine_ops`), and `content_sha256` of public item metadata.
- **Automatic Trigger Invalidation:** `AFTER UPDATE OR DELETE` triggers on `public.materials`, `public.services`, `public.material_categories`, `public.service_categories`, and `public.material_units` immediately delete affected embeddings whenever specs, names, codes, units, categories, or `is_active` change. Price-only updates leave semantic vectors intact while always serving live selling prices.
- **RPC Boundaries:** Direct client writes are revoked; `upsert_catalogue_item_embeddings` requires `owner`/`admin`/`estimator` role + same-company item verification (`SECURITY DEFINER SET search_path = ''`), while `search_catalogue_item_embeddings` filters active-only rows inside `p_company_id`.

---

## 5. Graceful Non-AI & Quota-Limit Fallback

When `AI_ENABLED=false`, `GEMINI_API_KEY` is absent, `company_ai_settings` restricts usage, or upstream returns HTTP `429`/`503`:
- Matching continues automatically using Stage 1–3 (exact codes, normalized specs, fuzzy typos, unit checks, and keyword/FTS approved history) and returns a non-blocking `semantic_notice`.

---

## 6. Measured Synthetic Evaluation Benchmark (`test_catalogue_matching.py`)

Measured on an 18-query synthetic electrical contractor evaluation suite against a 21-item active/archived company catalogue (including spelling errors, `mm²` equivalents, multi-brand ambiguity, combined supply+install, 5 electrical conflict traps, and absent items):

| Evaluation Mode | Matchable Top-1 Accuracy | Recall@3 | Recall@5 | Incorrect High-Confidence Matches | Unmatched Detection | Deterministic Resolved | AI Requests Used | Batch Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Offline Deterministic (`AI_ENABLED=false`) | `1.000` | `1.000` | `1.000` | `0` | `1.000` | `7 / 18` | `0` | `785.38 ms` |
| Hybrid AI Semantic (warmed index, mocked batch embed) | `1.000` | `1.000` | `1.000` | `0` | `1.000` | `7 / 18` | `1` (batched) | `880.24 ms` |

---

## 7. Known Limitations & Verification Status

1. **Migration `0022` & Live Verification Complete:** `0022_catalogue_matching.sql` and `verify_0022_catalogue_matching.sql` passed local PostgreSQL 16 + `pgvector` execution (`0001`–`0022` + `6` verification scripts in `1m13s`), `libpg_query` AST checks (`24 passed`), remote Supabase SQL Editor execution, live backend `test_catalogue_matching_live.py`, and live Playwright `milestone-4-3-matching.live.spec.ts`.
2. **Real Gemini Semantic Variance:** Automated live tests script `AIProvider` embeddings to avoid paid Gemini API calls; live `gemini-embedding-001` ranking quality on real contractor phrasing awaits explicit opt-in evaluation.
3. **Rate Estimation Boundary:** Historical rate suggestions remain intentionally separated for Milestone 4.5.
