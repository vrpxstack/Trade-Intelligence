# Architecture – v0.3.4

## Data layers

1. **Raw import layer** – `source_batches` and `raw_source_rows` preserve original imported records and provenance.
2. **Operational layer** – `invoice_master` and `shipping_bill_records` support invoice-to-shipping-bill reconciliation.
3. **Cleaner layer** – `cleaner/sap_sales_cleaner.py` exposes the established SAP Sales Cleaner v7 Faster transformations. Company-specific values are loaded from `sap_sales_cleaner_profile.json` in the private database folder; the profile is not part of the public repository.
4. **Clean sales fact layer** – `cleaned_sales_fact_lines` stores one cleaned row per SAP Item-wise Sales source row, keyed by `source_raw_row_id`.
5. **Validation layer** – `cleaned_sales_validation` stores row-level GST, duplicate and total-reconciliation outcomes.
6. **Classification layer** – `sales_sector_mappings` maps customer names or product codes to user-defined sectors.
7. **Presentation layer** – Streamlit queries the cleaned SQLite facts for filters, KPIs, trends and paginated detail rows.

## Sales fact grain

The grain of `cleaned_sales_fact_lines` is one SAP Item-wise Sales source row (one invoice item line). Duplicate invoice/code/batch combinations are retained and flagged. Do not sum invoice-header totals from SAP Export Sales across item rows. Use `line_amount` or `total_amount` for item-line analysis and `COUNT(DISTINCT invoice_no)` for invoice counts.

## v0.3.4 SAP import lifecycle

- SAP Item-wise Sales is the UTF-16/tab-delimited text export saved with an `.xls` extension. It is not parsed as a binary Excel workbook.
- The application importer reads the seekable upload as a stream and yields 25,000-row DataFrame chunks. It hashes the upload in fixed-size binary blocks before parsing; it does not call `UploadedFile.getvalue()`.
- The item-wise sales header is checked for 49 or 51 columns. The leading `#` marker is removed from the first header label before source-header validation.
- Each chunk is passed through the existing `clean_dataframe` function and the private cleaner profile. The existing rules remain the sole source for domestic/export, inter-branch, commercial/sample, scrap, marketing, bank-charge and GST validation decisions.
- Raw payloads are inserted into `raw_source_rows`; cleaned output and validation rows are inserted into `cleaned_sales_fact_lines` and `cleaned_sales_validation`. These are distinct data layers.
- Raw, cleaned, validation, batch and audit changes are committed together. Any parser, cleaner, duplicate or database error rolls back the new batch. Earlier batches are not changed.
- Duplicate fingerprints are staged in SQLite temporary tables. The importer rejects a duplicate inside a file, a duplicate spanning chunks, or overlap with an earlier active batch. An exact file hash match is treated as an already-imported file and does not add records.
- `normalization_runs` records the cleaner run performed as part of the import. The ordinary **Run SAP Sales Cleaner** action remains available for legacy batches, forced rebuilds or future cleaner-version changes.
- SAP Export Sales uses the same streaming text reader but its own required-header validation; the 49-column width check is specific to SAP Item-wise Sales.

## Cleaning and validation

Raw source rows are immutable. Cleaner output is stored separately and can be rebuilt from raw data. The cleaner profile holds private invoice prefixes, customer names and party-name matching rules; never commit the profile to Git. A missing profile is a hard error, not a reason to fall back to generic classifications.

## Performance

- The SAP application importer uses 25,000-row chunks, progress callbacks and `executemany` bulk inserts.
- The file hash is calculated in fixed-size blocks. Text decoding and CSV tokenization are incremental.
- Duplicate fingerprints are staged in temporary SQLite tables rather than materializing the full historical raw dataset in Python.
- The dashboard uses indexes on date, product, family, division, branch, customer, invoice and classification. Small categorical option lists and summary queries are cached. Detail rows are paginated and fetched only on demand.

## Sector classification

The SAP source has no sector field. `sales_sector_mappings` supports `CUSTOMER` and `PRODUCT` mappings. Customer mapping takes precedence, then product mapping, then `Unmapped`.

## Currency and amounts

The item-wise SAP source has no currency column. The Sales Explorer does not infer currency or perform conversions.

## Migrations and compatibility

v0.3.4 adds no database migration. It uses the existing tables introduced by migrations 002, 004 and 005. It does not delete or rewrite existing raw rows, v0.3.0 facts, existing cleaned facts, operational reconciliation records or the invoice↔IRM allocation table.
