# Invoice extraction eval (step 3.8)

- Model: `gemini-3.5-flash-lite` · run on 2026-11-10
- Invoices: 30 generated PDFs, 3 layouts (`data/invoices/`, answers in `ground_truth.json`)
- Extraction failures: 0/30
- **Field accuracy: 210/210 (100.0%)**
- **Line-item match rate: 164/164 (100.0%)**
- Invoices fully right (every field and row): 30/30
- **Bad invoices caught for the right reason: 3/3**
- False alarms (correct invoices flagged): 0/27

Exact match on exact values: an amount off by one fils, or a name with one
letter different, counts as wrong. Review uses the extracted values, reviewed
in file order like real uploads (so #25 is a duplicate only if #19 was read
right too).

Limits: these are clean, text-based PDFs generated from 3 templates, so this
measures the pipeline on known layouts, not real-world robustness. Real supplier
invoices (scans, unusual layouts, discounts, multi-page) would score lower.

## Per field

| Field | Correct | Accuracy |
|---|---|---|
| supplier_name | 30/30 | 100.0% |
| invoice_number | 30/30 | 100.0% |
| invoice_date | 30/30 | 100.0% |
| currency | 30/30 | 100.0% |
| subtotal | 30/30 | 100.0% |
| tax | 30/30 | 100.0% |
| total | 30/30 | 100.0% |

## Per layout

| Layout | Invoices | Field accuracy | Line items | Fully right |
|---|---|---|---|---|
| classic | 10 | 100.0% | 58/58 | 10/10 |
| local | 10 | 100.0% | 43/43 | 10/10 |
| modern | 10 | 100.0% | 63/63 | 10/10 |

## Deliberately wrong invoices

| File | Deliberate error | Must be flagged as | Flagged as | Caught |
|---|---|---|---|---|
| invoice_09.pdf | wrong_total | arithmetic | arithmetic | yes |
| invoice_17.pdf | wrong_line_math | arithmetic | arithmetic | yes |
| invoice_25.pdf | duplicate_number | duplicate_number | duplicate_number | yes |

## False alarms

None: every correct invoice was reviewed `ok`.

## Mismatches

None: every field and every row was extracted exactly.
