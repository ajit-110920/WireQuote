# Historical Hybrid Search, Chunking & Embedding Architecture (Milestone 4.2)

## 1. Structure-Aware Chunking (`chunking.py`)

Rather than fixed character sliding windows that sever line item descriptions from their rates or technical specs, `build_historical_chunks(...)` emits cohesive semantic groups:
- **`quotation_overview`**: document title, quotation reference, date, currency, project summary, quoted total.
- **`material_item` / `labour_service_item`**: full item description, brand, model number, technical specs, quantity, unit, unit rate, line amount, and source locator (`Page P, Table T, Row R`) kept intact in a single chunk.
- **`commercial_terms`**: payment terms, requested advance, tax info, and warranty/validity notes.

Customer contact headers, phone numbers, emails, PANs, and GSTINs are redacted prior to indexing (`redact_pii_for_ai`).

---

## 2. Embedding Model, Dimensionality & Normalization Decision

- **Model:** `gemini-embedding-001` (verified via live `models.get` in Milestone 4.1; `2,048` input token limit; default native vector `3072` dimensions).
- **Index Compatibility Constraint:** `pgvector` standard `hnsw` (`extensions.vector_cosine_ops`) supports at most `2000` dimensions for `vector` columns. Blindly creating an HNSW index on `vector(3072)` fails at DDL time.
- **768 vs. 1536 Evaluation:**
  - `768` dimensions halves storage/RAM (`3,072` bytes/vector vs. `6,144` bytes/vector) with official MTEB `67.99`.
  - `1536` dimensions achieves official MTEB `68.17` (matching `2048+` retrieval quality while remaining comfortably under pgvector's `2000`-dim HNSW cap and retaining sharper headroom for fine-grained electrical rating combinations).
  - **Mandatory Normalization Rule:** Unlike newer Matryoshka endpoints, `gemini-embedding-001` returns unnormalized vectors when `output_dimensionality < 3072`. WireQuote explicitly runs **L2 normalization** (`l2_normalize_vector`) on every `1536`-dim document (`RETRIEVAL_DOCUMENT`) and query (`RETRIEVAL_QUERY`) embedding before storage or cosine similarity (`<=>`).
  - **Versioned Embeddings (`historical_chunk_embeddings`):** Each vector records `embedding_model`, `embedding_dimensions = 1536`, `embedding_config_version = 'gemini-embedding-001:d1536:l2:v1'`, `task_type`, and `is_normalized = true`, supporting clean future re-indexing without mixing vector spaces.

---

## 3. Hybrid Search & Spec-Mismatch Prevention (`search.py` + `hybrid_search_historical_chunks`)

Contractor queries combine lexical keywords, exact rating/model tokens, and vector similarity inside PostgreSQL `hybrid_search_historical_chunks`:
1. **Exact Specification & Model Tokenization (`extract_electrical_spec_tokens`):** Normalizes ratings such as `4c`, `16sqmm`, `4c_16sqmm`, `32a`, `10ka`, `11kv`, `xlpe`, `armoured`, `mcb`, `mccb`, and alphanumeric model codes (`NSX100F`) into `exact_codes text[]` indexed with GIN.
2. **Full-Text Search (FTS):** Stored generated `fts_tsv` (`to_tsvector('english', ...)`) indexed with GIN and ranked via `ts_rank_cd`.
3. **Semantic Vector Similarity:** `extensions.vector(1536)` HNSW cosine similarity (`vector_cosine_ops`) when AI is enabled and authorized; degrades cleanly to FTS + exact spec search when AI is disabled or quota-exhausted.
4. **Weighted Reciprocal Rank Fusion (RRF, `k = 60`):**
   $$\text{RRF} = \frac{1.0}{60 + r_{\text{fts}}} + \frac{1.4}{60 + r_{\text{exact}}} + \frac{1.0}{60 + r_{\text{vec}}}$$
   Exact electrical rating matches receive a `1.4x` RRF boost so `4 Core 16 sq mm` strictly outranks `4 Core 25 sq mm`, and `32A MCB` strictly outranks `63A MCCB`.

---

## 4. Synthetic & Live Embedding Retrieval Evaluation Results

- **Offline Synthetic Benchmark (`test_historical_intelligence.py`):** Measured on an **8-document, 6-query synthetic electrical contractor evaluation benchmark** (deterministic L2 domain-weighted vectors + SQL RRF logic in `_FakeHistoricalSupabaseStore`):
  - `semantic_768`: `Recall@1 = 1.000`, `Recall@3 = 1.000`, `MRR = 1.000`
  - `semantic_1536`: `Recall@1 = 1.000`, `Recall@3 = 1.000`, `MRR = 1.000`
  - `hybrid_1536_rrf`: `Recall@1 = 1.000` across all 6 queries (`4 core 16 sq mm armoured cable`, `32A MCB installation`, `HT panel installation labour`, `Commercial office wiring`, `Earthing installation`, `NSX100F breaker`), with zero rating-conflation errors (`Doc 4C 16sqmm` ranked strictly ahead of `Doc 4C 25sqmm`; `Doc 32A MCB` strictly ahead of `Doc 63A MCCB`).
- **Live Opt-In Gemini Embedding & Extraction Evaluation (`test_ai_live_opt_in.py`):** Verified against real `gemini-embedding-001` (`L2`-normalized) and `gemini-4-hydrogen`:
  - `semantic_768`: `Recall@1 = 1.0`, `Recall@3 = 1.0`, `MRR = 1.0`
  - `semantic_1536`: `Recall@1 = 1.0`, `Recall@3 = 1.0`, `MRR = 1.0`
  - `hybrid_1536_rrf`: `Recall@1 = 1.000`
  - Structured extraction (`scenarios=2`): `narrative_items=3`, `rate_exact_match=3/3`, `injection_blocked=True`, `noisy_missing_rate_preserved=True`.
- **PostgreSQL `pgvector` & Post-Edit Freshness (`0021`):** Live `pgvector` HNSW parity and `hybrid_search_historical_chunks` execution pass in containerized PostgreSQL 16 + `pgvector` (`verify_milestone_4_2.sql`, `verify_0018`, `verify_0021`) and live Supabase (`test_historical_live.py`). Because `save_historical_extraction_review` deletes stale chunks/embeddings immediately upon edit (`0021`) and `indexing_only` re-indexes reviewed PostgreSQL rows with `:.2f` money formatting (`chunking.py`), outdated historical rates (e.g. `450.00`) are never returned once corrected (`475.00`) and re-indexed. Real contractor archive evaluation remains intentionally unexecuted to avoid uploading private contractor quotations without explicit authorization.

---

## 5. Planned Performance Optimization: HNSW & GIN Index Utilization

Migration `0018` fixes the runtime `42703` `vec_similarity` sorting error and ensures missing embeddings sort last (`NULLS LAST`) inside `vector_rank` without altering retrieval semantics or response contracts. However, inspection of the current single-pass `eligible` CTE highlights a **deferred query-plan optimization item** for larger per-tenant archives:

- **Current Limitation:** `eligible` evaluates FTS (`ts_rank_cd` inside `CASE`), exact/substring (`= ANY` plus `LIKE '%term%'` subquery), and `LEFT JOIN historical_chunk_embeddings` cosine distance (`e.embedding <=> query_vec`) across all active, non-rejected chunks belonging to `p_company_id` before filtering matched rows in `ranked`. Because vector ordering sits inside a `CASE` projection across a joined filtered table rather than an isolated inner top-K `ORDER BY e.embedding OPERATOR(extensions.<=>) ... LIMIT k` index scan, PostgreSQL cannot use `idx_historical_chunk_embeddings_hnsw` as an ANN top-K index scan, and selective `idx_historical_chunks_fts_tsv` / `idx_historical_chunks_exact_codes` GIN bitmap scans are bypassed by the combined `CASE` structure.
- **Planned Future Task (Not Implemented in Milestone 4.2):** Refactor `hybrid_search_historical_chunks` into separate per-channel top-K candidate CTEs (`fts_candidates` using `c.fts_tsv @@ v_tsq`, `exact_candidates` using GIN `c.exact_codes && v_exact_terms` / trigram follow-up, and `vector_candidates` using an inner `ORDER BY e.embedding OPERATOR(extensions.<=>) v_query_vec LIMIT k` ANN scan joined back to company metadata) before computing RRF scores, preserving tenant isolation, review filters, and exact ranking parity.
