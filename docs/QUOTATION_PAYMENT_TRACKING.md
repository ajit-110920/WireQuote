# WireQuote Requested Advance, Payment Ledger & Balance Statements

## 1. Requested Advance Configuration

Draft quotations support authoritative `requested_advance_type` (`none`, `percentage`, `fixed`) and `requested_advance_value`:
- Calculated deterministically with Python `Decimal` (`ROUND_HALF_UP`) and enforced identically inside PostgreSQL (`chk_quotations_requested_advance_math` and `save_quotation_draft`):
  - `none` → `0.00`
  - `percentage` → `round(grand_total * value / 100, 2)` (`0.00` to `100.00`)
  - `fixed` → `round(value, 2)` capped strictly `<= grand_total`

## 2. Append-Only Payment & Reversal Ledger

`public.quotation_payments` stores an immutable append-only financial ledger:
- `entry_type`: `'payment'` or `'reversal'` (`reversed_payment_id` references original payment 1:1 uniquely).
- Supported `payment_category`: `advance`, `milestone`, `balance`.
- Supported `payment_method`: `bank_transfer`, `upi`, `cash`, `cheque`, `card`, `other`.
- Direct `INSERT`, `UPDATE`, and `DELETE` privileges from `authenticated` are revoked (`SELECT` only under RLS + `block_append_only_mutations` trigger).
- All writes go through `SECURITY DEFINER` RPCs (`record_quotation_payment` and `reverse_quotation_payment`) restricted to `owner` and `admin`.

### Concurrency, Idempotency & Integrity Safeguards
- Both RPCs acquire `SELECT ... FROM public.quotations ... FOR UPDATE` before computing balances, eliminating lost updates and concurrent overpayment races across connections.
- Every write requires a client `idempotency_key` scoped by unique index `(company_id, quotation_id, idempotency_key)` so retries return the original record (`idempotent_replay: true`) without double-counting.
- Payments exceeding `outstanding_balance` or recorded against `draft`, `rejected`, `expired`, `superseded`, or archived quotations are rejected.
- Reversing a payment appends an offsetting `'reversal'` row (single-reversal enforced via `uq_quotation_payments_single_reversal`) without deleting or mutating historical rows.
- `quotations` maintains `chk_quotations_payment_balance_math`: `total_received >= 0`, `outstanding_balance >= 0`, and `total_received + outstanding_balance = grand_total`.

## 3. Confidentiality & Separate Balance Statements

- Viewer users (`role = 'viewer'`) receive `QuotationPaymentViewerEntryResponse`, omitting internal payment `notes`.
- To preserve the immutability of already issued quotation PDF/DOCX artifacts while giving contractors an up-to-date receipt summary for customers, payment & balance statements use dedicated endpoints:
  - `GET /api/v1/quotations/{id}/documents/balance-summary/preview`
  - `GET /api/v1/quotations/{id}/documents/balance-summary/pdf`
  - `GET /api/v1/quotations/{id}/documents/balance-summary/docx`
- Balance statements always exclude confidential payment `notes`, raw internal references, and internal contractor notes while displaying the immutable quotation totals alongside `requested_advance_amount`, recorded payment/reversal history, `total_received`, and `outstanding_balance`.
