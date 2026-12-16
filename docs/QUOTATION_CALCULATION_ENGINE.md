# WireQuote Quotation Calculation & Numbering Engine Specification

This document defines the financial rules, rounding invariants, GST treatment, and numbering allocation architecture implemented in Milestone 3.4.

## 1. Authoritative Financial Calculation Engine (`backend/app/services/quotation_calculator.py`)

All monetary calculations are executed server-side using Python `decimal.Decimal` (never IEEE-754 binary floats) AND enforced authoritatively inside PostgreSQL (`0009_quotation_financial_integrity.sql`). The frontend preview calls `POST /api/v1/quotations/calculate` so UI totals reconcile identically with saved database totals. Client-submitted calculated totals are forbidden on API schemas (`ConfigDict(extra="forbid")`), ignored and recomputed inside `public.save_quotation_draft()`, and backed by database reconciliation `CHECK` constraints (`chk_quotation_items_line_math`, `chk_quotations_totals_math`) plus revoked direct table `INSERT`/`UPDATE` grants.

### Calculation Order & Rounding Strategy

- **Precision:** Quantities accept up to 3 decimal places (`0.001`, rounded `ROUND_HALF_UP`). Monetary values and GST rates round to 2 decimal places (`0.01`, `ROUND_HALF_UP`).
- **Step 1 — Line Gross & Item Discount:**
  - *GST Exclusive mode:*
    - `line_gross = round2(quantity × unit_price)`
    - `line_item_discount = round2(line_gross × discount_value / 100)` (`percentage`) or `round2(discount_value)` (`fixed`, must satisfy `<= line_gross`)
    - `line_net_amount = line_gross - line_item_discount`
  - *GST Inclusive mode:*
    - Discounts reduce the inclusive line extended price first, then GST is extracted via divisor `1 + (effective_gst_rate / 100)`:
    - `line_gross = round2(gross_inclusive / divisor)`
    - `line_net_amount = round2(net_inclusive / divisor)`
    - `line_item_discount = line_gross - line_net_amount`
- **Step 2 — Quotation-Level Discount & Mixed-GST Allocation:**
  - `net_before_quote_discount = sum(line_net_amount)`
  - `quote_discount_amount` (`percentage` or `fixed`, validated `<= net_before_quote_discount`) is allocated proportionally across positive-net taxable lines (whenever total taxable net covers the discount; otherwise proportionally across all positive-net lines) using floor-to-cent truncation followed by largest-remainder cent distribution so:
    - `sum(line_quote_discount) == quote_discount_amount` (zero paise/cent drift).
- **Step 3 — Line Taxable Base & GST Computation:**
  - `line_taxable_amount = line_net_amount - line_quote_discount`
  - `zero_rated` and `exempt` lines enforce `gst_rate = 0.00` and `line_tax_amount = 0.00`.
  - `taxable` lines compute `line_tax_amount = round2(line_taxable_amount × gst_rate / 100)`.
  - `line_total = line_taxable_amount + line_tax_amount`.
- **Step 4 — CGST / SGST vs. IGST Treatment (No Guessing):**
  - If `tax_mode = 'cgst_sgst'`, `cgst_amount = round2(tax_amount / 2)` and `sgst_amount = tax_amount - cgst_amount` (`igst_amount = 0.00`).
  - If `tax_mode = 'igst'`, `igst_amount = tax_amount` (`cgst_amount = sgst_amount = 0.00`).
  - If `tax_mode = 'auto'`, normalized `company_state` and `place_of_supply_state` are compared: matching selects `cgst_sgst`; distinct selects `igst`. If either state is absent, `resolved_tax_supply` remains `unassigned` without fabricating a supply split or altering GST amounts.

## 2. Company-Specific Atomic Quotation Numbering (`0008_quotations.sql`)

- **Timing of Allocation:** Quotation numbers are allocated **atomically on draft creation** (`POST /api/v1/quotations` inside PostgreSQL `save_quotation_draft`) so every saved draft has an immediate, traceable identifier.
- **Immutability & Non-Reuse:** Once assigned, `quotation_number`, `financial_year`, and `sequence_number` are protected by `guard_quotation_changes()` trigger and never change on draft updates or archiving.
- **Concurrency Safety:** Rather than `MAX(number) + 1`, `save_quotation_draft` atomically increments `(company_id, financial_year_key)` inside `public.quotation_number_sequences` using PostgreSQL `INSERT ... ON CONFLICT DO UPDATE ... RETURNING last_number`.
- **Financial Year Rules:** Supports configurable prefix, separator, zero-padding (`2–8`), minimum starting number, and optional April–March financial year formatting (`YY-YY` or `YYYY-YY`). Numbering settings are restricted to company `owner` and `admin` roles at both FastAPI and RLS levels.

## 3. Security, Concurrency & Historical Snapshot Isolation

- **Database Privilege Boundary (`0009`):** Direct `INSERT`, `UPDATE`, and `DELETE` privileges on `quotations`, `quotation_sections`, `quotation_items`, and `quotation_internal_notes` are revoked from `authenticated`. Draft mutations run strictly through `public.save_quotation_draft()`, and owner/admin archive toggles run exclusively through `public.set_quotation_active_state()`. No writable custom session GUCs are relied upon for authorization.
- **Historical Snapshots & Authorized Overrides:** Customer billing/site/tax details are captured authoritatively from `public.customers` on quotation creation and preserved unchanged during subsequent draft edits unless `customer_id` changes or `refresh_customer_snapshot = true` is explicitly passed. Per-line descriptions, units, GST rates, and authorized contractor `unit_price` overrides are persisted per quotation independently of future catalogue edits.
- **Cost Confidentiality:** `quotations` and `quotation_items` never store or join `material_costs` (`purchase_price`) or `service_costs` (`cost_price`). Contractor `internal_notes` are stored in `public.quotation_internal_notes` with RLS denying `viewer` reads/writes.
- **Optimistic Concurrency:** Updates check `p_expected_version` under `SELECT ... FOR UPDATE`; stale saves raise SQLSTATE `40001` mapped to HTTP `409 Conflict`, preventing silent overwrites.

## 4. Requested Advance & Payment Balance Invariants (`0012`)

- **Requested Advance:** Supports `requested_advance_type` (`none`, `percentage`, `fixed`) validated in `Decimal` (`quotation_calculator.py`) and PostgreSQL (`chk_quotations_requested_advance_math` in `0012`). `percentage` is bounded `0..100` and computed as `round2(grand_total * value / 100)`; `fixed` is bounded `0..grand_total`.
- **Balance Reconciliation:** Quotations enforce `total_received >= 0`, `outstanding_balance >= 0`, and `total_received + outstanding_balance = grand_total` via `chk_quotations_payment_balance_math`. Authoritative totals never change after finalization when payments or reversals are recorded in `quotation_payments`.
