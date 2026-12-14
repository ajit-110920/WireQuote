-- WireQuote Read-Only Pre-Migration 0009 Audit
-- Execute this BEFORE applying 0009_quotation_financial_integrity.sql in Supabase SQL Editor.
-- Does NOT modify, delete, or overwrite any existing quotation records.

-- 1. Check existing quotation_items for line-level algebraic mismatches
SELECT
    id,
    company_id,
    quotation_id,
    name,
    line_gross,
    line_item_discount,
    line_net_amount,
    line_quote_discount,
    line_taxable_amount,
    line_tax_amount,
    line_total
FROM public.quotation_items
WHERE line_net_amount <> line_gross - line_item_discount
   OR line_taxable_amount <> line_net_amount - line_quote_discount
   OR line_total <> line_taxable_amount + line_tax_amount
ORDER BY quotation_id, sort_order;

-- 2. Check existing quotations for summary algebraic mismatches or tax split discrepancies
SELECT
    id,
    company_id,
    quotation_number,
    status,
    resolved_tax_supply,
    gross_subtotal,
    item_discount_total,
    net_before_quote_discount,
    quote_discount_amount,
    taxable_amount,
    tax_amount,
    cgst_amount,
    sgst_amount,
    igst_amount,
    grand_total
FROM public.quotations
WHERE net_before_quote_discount <> gross_subtotal - item_discount_total
   OR taxable_amount <> net_before_quote_discount - quote_discount_amount
   OR grand_total <> taxable_amount + tax_amount
   OR NOT (
       (resolved_tax_supply = 'cgst_sgst' AND igst_amount = 0 AND cgst_amount + sgst_amount = tax_amount)
       OR (resolved_tax_supply = 'igst' AND cgst_amount = 0 AND sgst_amount = 0 AND igst_amount = tax_amount)
       OR (resolved_tax_supply = 'unassigned' AND cgst_amount = 0 AND sgst_amount = 0 AND igst_amount = 0)
   )
ORDER BY created_at DESC;

-- 3. Check reconciliation between each quotation header and sum of its persisted line items
WITH item_sums AS (
    SELECT
        quotation_id,
        COALESCE(SUM(line_gross), 0.00) AS sum_gross,
        COALESCE(SUM(line_item_discount), 0.00) AS sum_item_disc,
        COALESCE(SUM(line_net_amount), 0.00) AS sum_net,
        COALESCE(SUM(line_quote_discount), 0.00) AS sum_quote_disc,
        COALESCE(SUM(line_taxable_amount), 0.00) AS sum_taxable,
        COALESCE(SUM(line_tax_amount), 0.00) AS sum_tax,
        COALESCE(SUM(line_total), 0.00) AS sum_total
    FROM public.quotation_items
    GROUP BY quotation_id
)
SELECT
    q.id AS quotation_id,
    q.company_id,
    q.quotation_number,
    q.gross_subtotal,
    COALESCE(s.sum_gross, 0.00) AS items_gross,
    q.quote_discount_amount,
    COALESCE(s.sum_quote_disc, 0.00) AS items_quote_disc,
    q.taxable_amount,
    COALESCE(s.sum_taxable, 0.00) AS items_taxable,
    q.tax_amount,
    COALESCE(s.sum_tax, 0.00) AS items_tax,
    q.grand_total,
    COALESCE(s.sum_total, 0.00) AS items_total
FROM public.quotations q
LEFT JOIN item_sums s ON s.quotation_id = q.id
WHERE q.gross_subtotal <> COALESCE(s.sum_gross, 0.00)
   OR q.item_discount_total <> COALESCE(s.sum_item_disc, 0.00)
   OR q.net_before_quote_discount <> COALESCE(s.sum_net, 0.00)
   OR q.quote_discount_amount <> COALESCE(s.sum_quote_disc, 0.00)
   OR q.taxable_amount <> COALESCE(s.sum_taxable, 0.00)
   OR q.tax_amount <> COALESCE(s.sum_tax, 0.00)
   OR q.grand_total <> COALESCE(s.sum_total, 0.00)
ORDER BY q.created_at DESC;
