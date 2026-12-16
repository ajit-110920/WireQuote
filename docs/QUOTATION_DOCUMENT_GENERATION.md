# WireQuote Quotation Document & PDF Generation Architecture (Milestone 3.5)

## 1. Library Evaluation & Selection Rationale

### PDF Generation: **ReportLab (`reportlab==5.1.3`) + Pillow (`pillow==13.0.0`)**
- **Cross-platform deployment**: Pure Python + self-contained C extension (`_rl_accel`) installs cleanly on both Windows development hosts and slim Linux containers without requiring GTK3, Cairo, Pango, LibreOffice (`soffice`), or headless Chromium binaries. (`WeasyPrint` was evaluated and rejected for runtime simplicity because Windows lacks native GTK3/Pango/GObject libraries and container footprints/process isolation become heavier.)
- **Multi-page BOQ control**: Native `Table(..., repeatRows=1, splitByRow=1)` repeats column headers cleanly across unlimited pages, `KeepTogether` prevents orphaned financial summary/signature blocks, and a two-pass `_NumberedCanvas` renders exact `Page X of Y` footers and subtle `DRAFT QUOTATION` watermarks.
- **Unicode & Indian Rupee (`₹`) support**: `_resolve_fonts()` discovers system TrueType fonts (`arial.ttf`/`segoeui.ttf` on Windows, `DejaVuSans.ttf`/`LiberationSans-Regular.ttf`/`NotoSans-Regular.ttf` on Linux), verifies `U+20B9` (`₹`) cmap glyph coverage before registration, embeds subset TTF glyphs directly in the PDF, and falls back to `INR` prefix safely if an OS image ever lacks `₹`. Because Windows system fonts (Arial / Segoe UI) are proprietary and not redistributed, Linux production containers should install `fonts-dejavu-core` (Bitstream Vera/Arev permissive license) or `fonts-liberation` / `fonts-noto-core` (SIL OFL 1.1).
- **Pinned Dependency Licenses**: `reportlab==5.1.3` (BSD), `python-docx==1.2.0` (MIT), `pillow==13.0.0` (MIT-CMU), and dev-only `pymupdf==2.2` (AGPL-3.0 / commercial, excluded from runtime `requirements.txt`).
- **Security**: All text rendered into `Paragraph` nodes is strictly XML-escaped (`xml.sax.saxutils.escape`), preventing HTML/SSRF/markup injection bugs.

### Editable Word Generation: **`python-docx==1.2.0`**
- Produces true editable OOXML (`.docx`) tables and styled paragraphs (never flattened screenshots) with `w:tblHeader` repeated headers, `w:cantSplit` rows, and native Word `PAGE`/`NUMPAGES` XML fields.

### Visual Verification Tooling (Dev-Only)
- **`pymupdf==2.2`** is pinned in `backend/requirements-dev.txt` for automated test extraction checks and rasterizing synthetic PDFs into PNGs for visual inspection.

---

## 2. Shared Data Pipeline & Confidentiality Boundaries

All three outputs (`preview`, `pdf`, `docx`) share one validated pipeline (`backend/app/services/quotation_document_data.py`):
1. `GET /api/v1/quotations/{id}/documents/{preview|pdf|docx}` resolves tenant membership via `get_tenant_context` using the caller's verified Supabase JWT.
2. Persisted quotation snapshots and line/header totals are loaded via `supabase.get_quotation_detail(..., include_internal_notes=False)` — `quotation_internal_notes`, `material_costs.purchase_price`, and `service_costs.cost_price` are never queried or mapped onto `QuotationDocumentData`.
3. Client requests cannot pass financial totals, raw external image URLs, or unvalidated paths; private assets (`logo`, `letterhead`, `signature`) inside the `company-assets` bucket are fetched exclusively with the caller's JWT and sanitized/re-encoded through Pillow (`<= 2 MB`, `<= 4000x4000`, PNG/JPEG/WebP only).
4. PDF/DOCX rendering is executed off the async FastAPI event loop via `anyio.to_thread.run_sync(...)` guarded by a bounded `asyncio.Semaphore(8)`.

---

## 3. Indian Amount-in-Words & Formatting

- `backend/app/services/amount_in_words.py` converts `Decimal` values using Indian numbering (`Crore`, `Lakh`, `Thousand`, `Hundred`) for `INR` (`Rupees One Lakh Twenty-Five Thousand Four Hundred Fifty and Seventy-Five Paise Only`) and international numbering (`Million`, `Billion`) for non-INR currencies (`USD`, `EUR`, `GBP`, `AUD`, `CAD`, `SGD`, `NZD`, `AED`, `JPY`).
- Currency amounts in INR use exact Indian lakh/crore grouping (`12,34,567.89`).

---

## 4. Database Templates & Historical Consistency

- Migration `0010_quotation_document_templates.sql` creates `public.quotation_document_templates` with 3 built-in layouts (`classic_contractor`, `modern_professional`, `detailed_boq`), optional dual-signature configuration (`show_customer_signature`, `customer_signatory_label`), `template_version` tracking, RLS, column-scoped grants (no `DELETE` grant; `is_default` & `template_version` omitted from direct `INSERT`/`UPDATE`), atomic default switching (`set_default_quotation_document_template`), starter seeding (`seed_default_quotation_document_templates`), and concurrency-checked quotation template assignment (`set_quotation_document_template` requiring `status = 'draft'` + `p_expected_version`).
- Additive migration `0011_quotation_template_concurrency_guard.sql` hardens `set_quotation_document_template` so omitting `p_expected_version` or passing `NULL` / `< 1` via direct PostgREST fails cleanly with SQLSTATE `40001` (`409 Conflict`), paired with FastAPI `AssignQuotationTemplateRequest.expected_version: int = Field(ge=1)` (`422` when omitted).
- **Non-misleading hidden optional columns**: When `show_gst_column` is disabled in `exclusive` GST mode (e.g., `Classic Contractor`), line amounts and multi-section subtotals display pre-tax `line_net_amount` labeled `Amount (Excl. Tax)` (reconciling row `Qty × Rate`, section subtotals, and `Gross Subtotal` directly above CGST/SGST/IGST), while inclusive mode and visible-GST layouts display `Amount (Incl. Tax)`. Whenever `show_discount_column` or `show_gst_column` is hidden on discounted or taxed lines, concise inline disclosures (`Discount: ...`, `GST: ... extra / incl.`) appear beneath the item description so pricing assumptions are never silently obscured.
- `company-assets` storage RLS policies are widened safely from `('logo')` to `('logo', 'letterhead', 'signature')` while remaining a private bucket.
- **Historical consistency (accurate behavior)**:
  - Quotation customer snapshots (`customer_*_snapshot`), line items, unit rates, discounts, GST treatments, and totals remain historically immutable once saved in `quotations` / `quotation_items`.
  - `quotations.template_version` stores the integer version number of the template row assigned at that time — it does **not** store a separate immutable snapshot of historical template settings. On draft generation, PDF/DOCX renderers read the current template row configuration and company profile branding. Immutable template/branding snapshots and stored finalized PDFs will be frozen on lifecycle finalization (`sent` / `approved` / revisions) in Milestone 3.6.
- **Requested Advance, Actual Advance Received & Outstanding Balance (Milestone 3.6 Financial Schema Spec)**:
  Real-world contractor quotations in the reference archive consistently include **Advance** and **Balance** summary lines (`51–52/53` PDFs and `17/17` DOCXs) immediately below `Total` / `Grand Total`. Because WireQuote's existing `quotations` table (`0008`–`0011`) persists only authoritative quotation totals (`grand_total`) without persisted advance fields, Milestone 3.5 documents never fabricate advance or balance amounts. Milestone 3.6 will introduce additive persisted columns and calculator/document support without altering `grand_total`:
  - **Requested advance** (`requested_advance_type`, `requested_advance_value`, `requested_advance_amount`) calculated authoritatively in PostgreSQL and Python Decimal.
  - **Actual advance received** (`actual_advance_received`, `>= 0` and `<= grand_total`, backed by auditable receipt/status transitions).
  - **Outstanding balance** (`outstanding_balance = ROUND(grand_total - actual_advance_received, 2)` and/or requested balance schedule), validated by database `CHECK` constraints.
  - **Advance and balance document presentation** across PDF, DOCX, and preview via dedicated template visibility toggles (`show_advance_balance`).

---

## 5. Contractor Archive Structural Alignment (Anonymized Summary)

Read-only structural analysis across the external historical contractor archive (`53` PDFs and `17` non-temp DOCXs; zero company/customer PII or pricing retained) confirmed these recurring format traits:
- **Compact 5-Column Grid**: `No. | Particulars | Qty. | Rate | Amount` (`53/53` PDFs, `16–17/17` DOCXs) without per-line item code/HSN/discount/GST columns (`0/70` show an itemized tax column).
- **Addressing & Metadata**: `To` / `M/s.` customer block paired with `Date` and reference/`Bill no:` (`50–52/53` PDFs), `In Words` summary (`47/53` PDFs, `13/17` DOCXs), and multi-section subtotals on multi-page estimates (`2/53` PDFs).
- **Dual Signatures**: Left `Customer Signature` (`48/53` PDFs, `15/17` DOCXs) paired with right contractor/proprietor authorization (`50/53` PDFs, `15/17` DOCXs).

**Starter Alignment**:
- `Classic Contractor` (`classic_contractor`) starter defaults use compact 5-column layout (`show_item_code = false`, `show_hsn_sac = false`, `show_discount_column = false`, `show_gst_column = false`), `To / M/s.` customer addressing, `show_gst_breakup = true` for tax transparency when GST applies, and dual signatures (`show_customer_signature = true`, `customer_signatory_label = 'Customer Signature'`).
- Multi-section quotations (`>= 2` named sections) display authoritative `Section Subtotal (Excl. Tax)` or `Section Subtotal (Incl. Tax)` rows summed consistently with the displayed line amount mode.
- `Modern Professional` and `Detailed BOQ` starter defaults remain untouched.

---

## 6. Measured Sample Generation Performance

Synthetic local benchmark via `backend/scripts/generate_sample_documents.py` (`ReportLab 5.1.3`, `python-docx 1.2.0`, Windows 11, Python 3.13.2):
- **Short quotation (2 items, Classic Contractor)**: PDF `123.2 ms` (`82,031 B`, 1 page), DOCX `139.9 ms` (`42,971 B`).
- **Typical contractor quotation (8 items, 3 sections, Modern Professional + logo + signature)**: PDF `113.9 ms` (`85,744 B`, 2 pages), DOCX `240.3 ms` (`45,264 B`).
- **Large multi-page BOQ (120 items, 4 sections, Detailed BOQ)**: PDF `1012.6 ms` (`115,085 B`, 12 pages), DOCX `2160.4 ms` (`51,291 B`).
- **Long technical descriptions & special XML chars (2 items, Classic Contractor)**: PDF `76.8 ms` (`84,152 B`, 2 pages), DOCX `138.2 ms` (`44,087 B`).
- **Mixed GST rates (0/5/12/18/28% + non-taxable) + IGST (5 items, Detailed BOQ)**: PDF `80.5 ms` (`82,958 B`, 1 page), DOCX `179.0 ms` (`43,695 B`).

---

## 7. Milestone 3.6 Finalized Snapshots, Advance/Balance Rows & Statements (`0012`–`0014`)

- **Immutable Finalized Document Snapshots (`3.6.0`)**: `POST /api/v1/quotations/{id}/finalize` registers a bounded, HMAC-attested attempt (`public.quotation_finalization_attempts`), renders and freezes PDF & DOCX artifacts into dedicated write-once private bucket `quotation-documents` (`{company_id}/quotations/{quotation_id}/final/{attempt_id}/quotation.{pdf|docx}`), verifies uploaded object bytes via SHA-256, verifies PostgreSQL HMAC-SHA256 attestation (`private.document_signing_secrets`), and records full `snapshot_payload`, `template_snapshot`, `company_snapshot`, `customer_snapshot`, and `advance_balance_snapshot` inside `public.quotation_document_snapshots`. Subsequent downloads verify live SHA-256 checksums and remain unaffected by later logo, branding, or template edits. (`0014_quotation_lifecycle_constraint_fix.sql` removes the legacy `quotations_status_check` constraint to permit `sent -> accepted` lifecycle transitions cleanly.)
- **Template Advance/Balance Visibility (`show_advance_balance`)**: Templates include `show_advance_balance` (default `true`) displaying configured `requested_advance_amount` cleanly without ever fabricating zero/placeholder payment rows.
- **Separate Current Balance & Payment Statements**: `GET /api/v1/quotations/{id}/documents/balance-summary/{preview|pdf|docx}` generates an up-to-date `"QUOTATION PAYMENT & BALANCE STATEMENT"` reflecting `total_received`, `outstanding_balance`, and recorded payment/reversal entries (strictly omitting confidential `notes`) without altering the original frozen quotation document.
- **DOCX verification scope**: Validated via automated OOXML structural inspection (`zipfile` + `lxml.etree` + `python-docx`), repeated-header (`w:tblHeader`) and row-split (`w:cantSplit`) XML verification, and end-to-end text/table extraction checks; Microsoft Word desktop COM visual rendering was intentionally skipped.

### Historical Planned Scope Check (Completed in Milestone 3.6)
- **Milestone 3.6 explicit implementation scope** (deferred from Milestone 3.5):
  1. Requested advance (authoritative percentage/fixed advance request configuration & calculation).
  2. Actual advance received (recorded advance receipts against quotations).
  3. Outstanding balance (DB-enforced `grand_total - actual_advance_received` reconciliation).
  4. Advance and balance document presentation across PDF, DOCX, and preview templates.
  5. Quotation lifecycle and revisions (`sent`, `approved`, `rejected`, `expired`, and versioned revisions).
  6. Immutable finalized document and template snapshots (freezing finalized PDFs and template config on transition out of `draft`).
  7. Historical branding consistency (freezing company profile & logo/letterhead/signature snapshots on finalized quotes).
  8. Frontend bundle optimization (code-splitting the `> 500 kB` Vite JS chunk advisory).
