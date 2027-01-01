## v0.3.13 – Shared HANA SQLite DB, shared cleaner rules, Custom Excel Export & SQL Explorer

- Adds read-only **Shared HANA DB** integration with `SAP-Daily-Sales-Automation` (schema `v3`):
  - First-time setup now accepts either an exact shared `.sqlite3` / `.db` / `.sqlite` file path or a local folder (`export_intelligence.db`), retaining the repo-boundary guard.
  - Isolates Trade Intelligence's operational migrations inside **`ti_schema_migrations`** (`TEXT`) when connected to a shared database (never modifying SDSA's `INTEGER` `schema_migrations` table).
  - Opens read-only URI connections (`mode=ro`, `query_only = ON`, `busy_timeout = 60000`) for Sales Explorer and Transit Insurance analytics queries against `v_sales_facts_active` (automatically excluding `CANCELLED` SAP invoices).
  - Keys caches on `get_db_file_signature()` (DB + WAL `mtime_ns:size`) so dashboards auto-refresh on the next interaction after a scheduled HANA pull commits.
  - Adds sidebar DB mode badge, live HANA sync status / failed-run warning in Sales Explorer, sole-writer guidance in Data Management, and SDSA table entries in Database Diagnostics.
  - Documents the cross-repo contract in [`docs/SHARED_DB_CONTRACT.md`](docs/SHARED_DB_CONTRACT.md).
- **Shared cleaner rules (`shared_cleaner_rules.json`):** `cleaner/profile.py` and `cleaner/sap_sales_cleaner.py` now prefer `<DB folder>/shared_cleaner_rules.json` matching `SAP-Daily-Sales-Automation`'s non-regex rule schema and `cleaner_rules_hash()`, while keeping legacy `sap_sales_cleaner_profile.json` working with regex validation and a deprecation warning.
- **Custom Excel Export & formula-safe `.xlsx` service:** Adds `core/excel_export_service.py` (streaming `openpyxl` write-only `.xlsx` with raw numeric formatting, real `DD-MM-YYYY` dates, CWE-1236 `data_type="s"` formula protection, frozen header, auto-filter, filename & sheet-name sanitization) and reusable `ui/export_panel.py` (quick presets, column picker, sheet picker, clamped row limit, custom filename, signature-guarded lazy builds) across **Sales Data Explorer**, **Transit Insurance**, and **Reconciliation** (plus validation issue Excel export).
- **Read-only SQL Query Explorer:** Adds a lazy-loaded browser SQL workspace (`core/sql_explorer_service.py`, `ui/sql_explorer.py`) backed by `mode=ro` + `PRAGMA query_only = ON`, single-statement read-only validation, starter templates, searchable schema browser, execution timing, and Excel/CSV downloads (no Jupyter or Python needed; optional external Jupyter snippet included).
- Fixes the silent ISO date month/day swap bug in `cleaner/sap_sales_cleaner.py` (`parse_invoice_dates()` parses `YYYY-MM-DD` / `YYYY/MM/DD` strictly Y-M-D and non-ISO strings day-first).
- Clamps pagination `number_input` state (`clamp_page_number()`) after filter changes, hides empty CSV download buttons, and makes `run_fragment()` fall back safely when `streamlit` is absent.
- Adds `tests/test_shared_db_integration.py`, `tests/test_shared_cleaner_parity.py` (exact 28-column + validation + hash parity with SDSA), and `tests/test_excel_and_sql_explorer.py`.

## v0.3.12 – Database optimisation, reconciliation reliability & stability

- Adds migration `007_v0312_reconciliation_and_indexes` (fixes `UNMATCHED_SHIPPING_BILL` `NOT NULL` constraint, prevents duplicate `NULL`-sided rows, adds `record_fingerprint`).
- Converts `reconcile_all()` to incremental diffing with `write_stats` and full `reviewed=1` protection (including cross-`invoice_no` manual links).
- Adds the **Database Diagnostics** workspace and `python -m scripts.db_baseline` CLI for file/WAL/table/payload JSON audits (including legacy `sales_fact_lines`), integrity checks, WAL checkpoints, online backups, `VACUUM`, and query plans.
- Fixes cross-chunk SAP `A/R Credit Memo` classification and duplicate flags, mixed-format date parsing, non-finite numbers, stale caches on void/restore, CSV formula injection, unescaped `LIKE` wildcards, binary `.xls` rejection, optional `chardet`, and offline-first `run_windows.bat` launches.
- See [`docs/UPGRADE_GUIDE-v0.3.12.md`](docs/UPGRADE_GUIDE-v0.3.12.md) before upgrading.

## v0.3.11 – SQLite storage optimisation

### v0.3.11 changes
- Removes the duplicate original SAP Item-wise Sales JSON payload from `cleaned_sales_fact_lines`; `raw_source_rows` remains the sole source-of-truth payload store.
- Retains cleaned structured columns, validation rows, raw-row foreign keys, import batches and historical source data.
- Adds a pre-migration SQLite online backup, disk-space preflight, row-count/foreign-key/integrity verification and post-migration `VACUUM`.
- New SAP imports and manual cleaner reprocessing no longer write duplicate source JSON into cleaned fact rows.
- The v0.3.8 Python 3.15 Windows launcher is retained.

## v0.3.11 – Database storage optimisation

This release removes the repeated original SAP Item-wise Sales JSON payload from `cleaned_sales_fact_lines`. The original imported row remains stored once in `raw_source_rows`; the cleaned fact keeps its `source_raw_row_id` relationship and the structured values used by analytics. Validation records and import-batch history are retained.

### Storage model

- `raw_source_rows.payload_json` is the retained original source payload.
- `cleaned_sales_fact_lines` stores cleaned, typed/normalised fields and the link to the originating raw row; it no longer stores a second copy of the full source JSON.
- `cleaned_sales_validation` continues to store row-level validation results separately.
- The migration does not delete raw imports, validation records, source batches, or unrelated reconciliation data.

### First-launch migration

Migration `006_v0311_remove_duplicate_cleaned_payload` rebuilds the cleaned sales fact table without `source_payload_json`. Before the rebuild, the application checks available disk space and creates a consistent SQLite online backup beside the active database (`*_pre_v0311_YYYYMMDD_HHMMSS.db`). It then verifies cleaned/raw row counts, foreign-key integrity and `PRAGMA integrity_check`, and runs `VACUUM` to compact the database. The pre-migration backup is retained for manual rollback.

The migration requires temporary disk space. Its preflight requires free space of at least 2.2 times the current main database file size. For a database around 768 MB, keep at least approximately 1.7 GB free; additional headroom is recommended. Do not interrupt the first launch while migration/compaction is running.

### Expected storage effect

The 26 December 2026 read-only audit measured 232.18 MB of JSON in `raw_source_rows.payload_json` and 230.07 MB in `cleaned_sales_fact_lines.source_payload_json`. Removing the second copy is expected to reduce storage materially, but the exact final database size depends on SQLite page layout, indexes and other records. The production database migration has not yet been run or measured; do not treat the audit's theoretical payload total as a guaranteed file-size reduction.

### Upgrade and rollback

See [`docs/UPGRADE_GUIDE-v0.3.11.md`](docs/UPGRADE_GUIDE-v0.3.11.md) for the upgrade sequence, disk-space requirements, verification and rollback instructions. Keep the generated pre-migration backup until Sales Explorer, Transit Insurance and reconciliation have been checked against the upgraded database.

### Scope note

This release optimises duplicate payload storage in cleaned SAP sales facts. It does not introduce an incremental reconciliation engine or remove other source payload columns from export, IRM, EDIS or utilisation tables. Those areas require separate dependency and storage audits.

## v0.3.10 – Sales Explorer analytics and Transit Insurance defaults

This release is based on **v0.3.8**, including its Python 3.15 virtual-environment launcher and pip bootstrap. It does not use the v0.3.9 global-Python/no-venv launcher.

### v0.3.10 changes
- Responsive KPI value wrapping in Sales Data Explorer and Transit Insurance to prevent long Indian-formatted values from being clipped.
- Transit Insurance defaults to **Total Amount (Incl. GST)** as the Sum Insured invoice-value basis, with **Invoice + 10%** enabled.
- Sales Data Explorer displays quantity totals grouped by UOM. Different UOMs are never combined.
- Sales Data Explorer supports MoM (selected month vs previous month) and YoY (selected month vs same month in prior year), including sales value changes and UOM-aware quantity comparisons.
- Top Product Families supports Top 5 / Top 10 selection.
- Sales charts use Indian number grouping for numeric axes, data labels and hover values.

No database migration is introduced. Existing SQLite data and the separately stored private cleaner profile remain in place.

## v0.3.8 – Windows launcher verification compatibility

Removes inline `python -c` launcher checks because the target Windows environment returned `Access is denied` for that invocation even though pip installed successfully. Existing virtual environments are checked using `python --version`; installed dependencies are checked using `python -m pip check`; Streamlit is checked using `python -m streamlit --version`. The launcher continues to require Python 3.15 and retains the pip `--python` bootstrap.

## v0.3.7 – Python 3.15 Windows launcher and pip bootstrap

The Windows launcher explicitly requires Python 3.15, creates virtual environments without invoking the failing ensurepip bootstrap, and uses the global Python 3.15 pip with pip's `--python` option to install pip into the project environment. It validates the environment, verifies required imports, and reports the failing setup stage. Existing database location and application data are unchanged.

## v0.3.6 – Indian numbering system

Numeric values throughout the interface use Indian comma grouping (for example, `1,23,45,678.00`). Monetary KPI values also show a compact lakh/crore equivalent alongside the exact amount. Tables, metrics and import progress use the same grouping convention. This is a display-only change: stored SQLite values, calculations and CSV exports are not rescaled or modified.

# Trade Intelligence

**Current release: v0.3.13 — Shared HANA SQLite database integration & ISO date fix**

**Integrated Sales, Export & Insurance Operations**

Trade Intelligence is an offline-first Windows application backed by SQLite. It imports source workbooks, preserves original records, and builds normalized operational and analytical tables for sales exploration and export reconciliation.

## v0.3.5 – SAP import compatibility and atomic cleaner persistence

The Sales Explorer now uses the established SAP Sales Cleaner v7 Faster transformation and validation rules before records enter the analytics fact table. The cleaned facts and row-level validation results are stored directly in SQLite; no intermediate Excel output is required.

### Sales data flow

1. Import SAP Item-wise Sales from the Data Import Centre. The UTF-16 tab-delimited `.xls` file is read in 25,000-row chunks; the item-wise format accepts either the legacy 49 columns or the current 51 columns. The two appended fields, `Sales Manager Code` and `Sales Manager Name`, are preserved in raw records.
2. Each chunk is passed through the existing SAP Sales Cleaner v7 Faster transformations and validations. No replacement classification engine is introduced.
3. Raw source payloads are inserted once into `raw_source_rows`; cleaned facts reference the source through `source_raw_row_id`, and row-level validation results are inserted into their separate SQLite table in the same transaction.
4. The entire import is committed only after all chunks pass structural checks. A parse, cleaner, database or duplicate error rolls back the new batch, leaving earlier batches untouched.
5. Sales Explorer and Transit Insurance query the committed SQLite facts directly. The **Run SAP Sales Cleaner** action remains available for deliberate reprocessing of older batches or after a cleaner-version change.

The cleaner preserves duplicate-looking invoice/item rows and flags them for review; it does not delete them. GST exceptions, missing required fields, negative values and total reconciliation differences are retained in the validation table.

### Private cleaner profile – required

Company-specific classification values are deliberately kept outside the public repository. Place the separately supplied `sap_sales_cleaner_profile.json` in the private SQLite database folder selected during first-time setup. Do not commit or share this file publicly. It contains the local invoice prefixes, sample-customer rules and company-specific inter-branch matching pattern needed to reproduce the existing cleaner's classifications.

If the profile is missing, the cleaner will stop with a clear error rather than silently applying incomplete classifications.

### Sales Explorer filters

The main filter panel focuses on commonly useful dimensions:

- Invoice date range
- Division and branch
- Product code search and product family
- Customer search and sector
- Sale type (Domestic / Export)
- Sale nature (Commercial / Sample)
- Sale category (Commercial / Scrap Sales / Marketing / Bank Charges)
- Invoice number search

Less useful high-cardinality filters such as serial/batch number, UOM, document type and party type have been removed from the main panel. Product/customer search uses text input rather than loading thousands of dropdown options. Filters are submitted together using **Apply filters**.

### Performance improvements

- SQLite indexes on the main date, product, division, branch, customer, invoice and classification fields.
- Cached filter options and dashboard query results.
- Filter options are limited to low-cardinality fields; product and customer use prefix search.
- Transaction details are loaded only when requested and are paginated.
- Dashboard detail queries no longer load 5,000 rows on every filter interaction.

### Sector classification

Sector is not a field in the SAP Item-wise Sales source. Maintain customer-to-sector or product-to-sector mappings in the Sector Mapping section. Customer mapping takes precedence over product mapping when both exist.

### Amounts

The item-wise SAP source does not provide a currency field. Amounts are shown in the source report's value basis without currency conversion. Choose `Amount` for the line amount before GST or `Total Amount` for the source total after GST.

## Existing functionality retained

- Source-specific import validation for SAP Item-wise Sales, SAP Export Sales, EDIS Shipping Bills, IRM Report and Utilization Report.
- SAP Unicode `.xls` imports; EDIS and IRM `.xlsx` imports; Utilization Report `.xlsx`, `.csv` and `.txt` imports.
- Streaming SHA-256 duplicate-file detection and conservative record-level overlap checks for SAP text exports.
- Raw source row preservation and reversible, audited batch voiding.
- 25,000-row SAP chunking, progress updates and rollback-safe raw + cleaned writes.
- Row-level SAP Cleaner v7 validation persisted alongside cleaned facts during import; previous batches remain reprocessable.
- Amount validation including SAP trailing-minus values.
- SAP Export Sales invoice normalization and EDIS shipping-bill normalization.
- Exact invoice-number matching between invoices and shipping bills; multiple shipping bills can link to one invoice.

## Application and data separation

The public Git repository contains generic application code only. The SQLite database, imported business records and private cleaner profile are stored separately from the application/repository folder.

## Upgrade from v0.3.2

1. Close Trade Intelligence.
2. Make a separate copy of the existing SQLite database folder.
3. Extract v0.3.5 into the application folder (or a new application folder).
4. Keep the existing private database folder and saved location unchanged.
5. Keep `sap_sales_cleaner_profile.json` in that private database folder. Do not copy it into the application or public repository.
6. Run `run_windows.bat`. v0.3.5 requires no new schema migration; it uses the existing raw, cleaned-fact, validation and normalization tables.
7. New SAP Item-wise Sales imports are cleaned and validated during the chunked import. Verify the imported, cleaned and validation row counts in the database/UI.
8. For SAP Item-wise Sales batches imported under v0.3.2 that have not yet been cleaned, open **Sales Data Explorer** and use **Run SAP Sales Cleaner** once. Existing raw rows are preserved.

Normalization is idempotent. If the same cleaner version has already processed a batch, it is not repeated. Raw rows are never changed. Voided batches are excluded from analytics.

## Run on Windows

1. Download or clone the repository.
2. Run `run_windows.bat`.
3. On first launch, select the private database folder.
4. The launcher binds Streamlit to `localhost` on port `8502` so it can run alongside an existing instance using port `8501`.

## SAP large-file import verification (v0.3.5)

A synthetic UTF-16 LE, tab-delimited SAP export with 49 columns, 195,999 data rows and a 174.44 MB file size was imported locally using 25,000-row chunks. The run committed 195,999 raw rows, 195,999 cleaned fact rows and 195,999 validation rows across 8 chunks in 42.89 seconds. This is a synthetic benchmark, not a measurement of the user's production file or production PC.

## Tests

Run from the project root:

```powershell
python -m unittest discover -s tests -v
```

Tests use synthetic data and a synthetic cleaner profile. Test an upgrade against a copy of the live database before using it operationally.

## Public repository safety

Never commit SQLite databases, the private cleaner profile, actual source workbooks, exported business data, customer details, credentials, tokens or logs. Review staged files before every push.

## Current limitations / next stages

- Sector mappings are user-maintained; the source SAP report does not contain a sector field.
- The full Marine Insurance Dashboard (policy register, coverage/exclusions, declarations and premium tracking) is not yet implemented; v0.3.2 adds the priority Transit Insurance monthly sales workspace.
- Advanced IRM-to-invoice allocation and bank realization dashboards are not complete.
- Invoice-to-shipping-bill matching remains a separate operational view based on SAP Export Sales and EDIS.

Current version: **v0.3.13**.


## Transit Insurance workspace (introduced in v0.3.2; retained in v0.3.5)

**v0.3.5 rule:** Marketing-category sales and Bank Charges are excluded from all three monthly insurance tables. Sample sales remain included unless their Sale Category is Marketing.

The Transit Insurance workspace reads the cleaned SAP Item-wise Sales facts directly from SQLite and shows three separate monthly tables: Domestic sales excluding Inter-Branch, Export sales, and Inter-Branch sales. Sample sales are intentionally included in each applicable category. Each table displays Amount (excluding GST) and Total Amount (including GST). The Sum Insured calculation can use either value and optionally apply a 10% uplift (Invoice + 10%). The uplift does not alter stored sales values. The SAP Item-wise Sales source has no currency field, so values are not currency-converted; confirm policy valuation terms before using SI for declarations.
