# Historical Document Processing & Extraction Pipeline (Milestone 4.2)

## 1. Upload Validation & Malware / Structural Safeguards (`file_security.py`)

Before persisting bytes to private `historical-documents` storage, `validate_historical_upload(...)` enforces:
- File extension allowlist (`.pdf`, `.docx`) and strict MIME validation (`application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`).
- Configurable maximum file size (`HISTORICAL_MAX_FILE_BYTES`, default `25 MB`) and batch size (`HISTORICAL_MAX_BATCH_FILES`, default `20`).
- Magic byte verification (`%PDF-` within first 1024 bytes; `PK\x03\x04` for DOCX OOXML ZIP containers).
- PDF security checks: encrypted/password-protected PDF rejection (`pypdf.PdfReader.is_encrypted`), active `/JavaScript`, `/JS`, `/Launch` script rejection, and malformed PDF detection.
- DOCX ZIP bomb & macro safeguards: max entry count (`2500`), max uncompressed size (`64 MB`), max compression ratio (`100:1`), path traversal check, rejection of `vbaProject*.bin` macro archives, and passive external `.rels` flagging without fetching remote URLs.
- Safe filename sanitization (`sanitize_historical_filename`) + atomic orphan storage cleanup if DB registration fails (`409` duplicate SHA-256 or `429` pending queue cap).

---

## 2. PDF / DOCX Extraction Library Selection & Licensing

| Library | Version | License | Role in Milestone 4.2 |
| --- | --- | --- | --- |
| `pdfplumber` | `0.11.11` | MIT | Native PDF text, layout geometry, and table extraction (`extract_tables`) |
| `pdfminer.six` | `20260107` | MIT | Underlying PDF text stream parser for `pdfplumber` |
| `pypdf` | `7.4.0` | BSD-3-Clause | Fast header, page count, encryption, and PDF action inspection |
| `pypdfium2` | `5.15.2` | BSD-3-Clause / Apache-2.0 | Optional page rasterization for OCR fallback |
| `python-docx` | `1.2.0` | MIT | Native Word paragraphs and OOXML tables |
| `pymupdf` | Dev-only | AGPL-3.0 | **Excluded from `requirements.txt`** due to AGPL licensing incompatibility |

---

## 3. Extraction Stages, Headers/Footers, OCR & Inconsistency Handling

1. **Page-Aware Native Extraction (`extractor.py`):**
   - Extracts per-page PDF text (`Page N`) and tables (`Page N, Table T, Row R`) or DOCX paragraphs and tables (`Document, Table T, Row R`).
   - Detects and removes repeated multi-page headers and footers appearing identically across >= 50% of pages (`>= 2` pages).
2. **Configurable Optional OCR Fallback & Known Host Limitations:**
   - Controlled by `HISTORICAL_OCR_ENABLED` (`false` by default). Pages with `< 15` non-whitespace characters trigger OCR via `pypdfium2` + `pytesseract` only if enabled and `tesseract` binary exists on `PATH`.
   - When all pages are scanned/image-only and OCR is `disabled` or `unavailable`, WireQuote raises an explicit `DocumentExtractionError(error_code="ocr_unavailable")` — never silently marking an empty extraction `'completed'`.
   - **Verified Limitation (Windows Dev/Runtime Host):** Rasterization (`pypdfium2`, producing `1191x1684` page renders), multi-page OCR header/footer deduplication, structured parsing of OCR output (`WQ-SCAN-01`), and fail-closed `ocr_unavailable` errors are verified via synthetic evaluation (`test_synthetic_ocr_pipeline_evaluation`), where `shutil.which("tesseract")` confirmed `host_tesseract=False` on this Windows host. Live scanned-PDF OCR execution therefore remains disabled until `tesseract` (and `pytesseract`) are provisioned on the worker runtime image.
3. **Deterministic + Hybrid Structured Parsing (`structured_parser.py`) & `indexing_only` Stage (`pipeline.py`):**
   - Parses Indian currency (`₹`, `Rs.`, `INR`, lakh/crore grouping like `12,34,567.89`), dates, quantities, units (`Nos`, `Mtr`, `Rmt`, `Set`, `Lot`, `Point`, `Job`), rates, line amounts, GST%, advance, and payment terms using `Decimal` arithmetic.
   - Preserves **raw** extracted strings alongside **normalized** values (`:.2f` monetary quantization) and never fabricates missing numbers (`null` + explicit `missing_value_flags`).
   - Compares sum of extracted item amounts against `quoted_total_normalized` and sets `financial_inconsistency_flagged = true` with details whenever discrepancy exceeds tolerance (`₹5.00`), without silently editing historical amounts.
   - For human-edited extractions queued with `stage = 'indexing_only'` (`0021`), `process_claimed_job` skips Storage download and file re-extraction, loading reviewed extraction headers and line items straight from PostgreSQL (`_extraction_payload_from_db_records`) so chunking and `1536`-dim embeddings preserve every human correction.

---

## 4. Persistent Worker Queue Deployment (`worker.py`)

- **Queue Table (`historical_processing_jobs`):** Durable PostgreSQL state machine (`queued`, `processing`, `completed`, `failed`, `cancelled`) with partial unique index preventing duplicate active/queued jobs per document.
- **Concurrency, Lease Integrity & Crash Recovery (`0019` + `pipeline.py`):**
  - `claim_historical_processing_job` claims queued jobs using `FOR UPDATE OF j SKIP LOCKED` while enforcing `HISTORICAL_WORKER_PER_TENANT_LIMIT` (`default = 2`) and reaping expired worker leases (`lease_expires_at < now()`), incrementing retries up to `max_attempts = 3`.
  - `heartbeat_historical_processing_job` locks the row `FOR UPDATE`, requires matching `claimed_by_user_id` and `worker_id`, verifies `status = 'processing'` and `lease_expires_at > now()`, and rejects renewals once a lease expires or a job is cancelled/settled.
  - `pipeline.py` handles heartbeat, extraction/chunk persistence, or failure-reporting HTTP `403`/`409` rejections via `WorkerLeaseLostError`, halting processing immediately without overwriting concurrent recovery or admin cancellation state.
- **Windows & Production Execution:**
  ```powershell
  backend\.venv\Scripts\python.exe backend\worker.py
  # Single pass (useful for smoke runs / cron):
  backend\.venv\Scripts\python.exe backend\worker.py --once
  ```
