# Changelog

## v0.3.13 – Shared HANA SQLite DB, shared cleaner rules, Custom Excel Export & SQL Explorer

### Added / changed
- **Shared database contract & adapter:** Added `docs/SHARED_DB_CONTRACT.md`. Updated `config.py` and `app.py` first-time setup to accept either an exact `.sqlite3` / `.db` / `.sqlite` file path (shared with `SAP-Daily-Sales-Automation` schema `v3`) or a local folder (`export_intelligence.db`), retaining the repo-boundary guard.
- **Migration isolation & read-only access (`core/database.py`):** Added `get_readonly_connection()` (`mode=ro`, `PRAGMA query_only = ON`, `busy_timeout = 60000`), `get_db_file_signature()` (DB + WAL `mtime_ns:size`), `is_shared_hana_db()`, and `ti_schema_migrations` (`TEXT`) isolation when opening a shared SDSA database (stripping legacy `INSERT ... INTO schema_migrations` statements in memory).
- **Live analytics routing:** Updated `core/sales_analytics_service.py` and `core/transit_insurance_service.py` to query `v_sales_facts_active` read-only in shared mode (excluding `CANCELLED` rows automatically) while preserving standalone `cleaned_sales_fact_lines` compatibility; added `get_hana_sync_status()` and `get_cleaner_validation_review_rows()`.
- **Shared cleaner rules (`cleaner/profile.py`, `cleaner/sap_sales_cleaner.py`):** Loads `<DB folder>/shared_cleaner_rules.json` (preferred, matching SDSA's plural non-regex format, `normalize_cleaner_rules()`, `_build_company_patterns()`, and `cleaner_rules_hash()`). Legacy `sap_sales_cleaner_profile.json` stays supported with `re.compile()` validation and a `DeprecationWarning`.
- **Formula-safe Excel exports & Custom Excel Export panel (`core/excel_export_service.py`, `ui/export_panel.py`):** Streaming `openpyxl` write-only `.xlsx` generator with raw numeric formats, `DD-MM-YYYY` dates, CWE-1236 `data_type="s"` formula protection, frozen header, auto-filter, and `sanitize_filename()` / `sanitize_sheet_name()`. Reusable panel adds quick presets, column picker, sheet picker, clamped row limit (up to 2,50,000), custom filename, and signature-guarded lazy builds across **Sales Data Explorer**, **Transit Insurance**, and **Reconciliation** (plus validation issue Excel export).
- **Read-only SQL Query Explorer (`core/sql_explorer_service.py`, `ui/sql_explorer.py`):** New lazy-loaded browser workspace using `mode=ro` + `PRAGMA query_only = ON`, strict single-statement read-only SQL validator, starter templates for shared/standalone DBs, searchable schema browser (`ui/cache.py:cached_db_schema`), execution timing, 2,000-row preview cap, Excel/CSV exports, and optional external Jupyter snippet.
- **Auto-refreshing UI & hardening:** Keyed `ui/cache.py:db_key()` on `get_db_file_signature()`; added sidebar mode badge (`Shared HANA DB (RO analytics)` / `Standalone DB`), live HANA sync status and failed-run warning in `ui/sales_explorer.py`, sole-writer notice in `ui/data_management.py`, shared SDSA table auditing in `core/db_maintenance_service.py`, `clamp_page_number()`, empty CSV button suppression, and headless-safe `run_fragment()` fallback in `ui/components.py`.
- **Correctness fix:** Fixed ISO date month/day swapping in `cleaner/sap_sales_cleaner.py` via `parse_invoice_dates()`.
- **Tests & version sync:** Added `tests/test_shared_db_integration.py`, `tests/test_shared_cleaner_parity.py` (exact 28-column + validation + hash parity with SDSA), and `tests/test_excel_and_sql_explorer.py`; aligned `README.md`, `CHANGELOG.md`, and `ui/theme.py` to `v0.3.13`.

## v0.3.12 – Database optimisation, reconciliation reliability & stability

### Added / changed
- **Migration 007 (`007_v0312_reconciliation_and_indexes`):** Rebuilds `invoice_shipping_reconciliation` so `invoice_id` is nullable (fixing the `NOT NULL` crash on `UNMATCHED_SHIPPING_BILL`), enforces `CHECK (invoice_id IS NOT NULL OR shipping_bill_id IS NOT NULL)`, adds partial unique indexes for `NULL` sides, and adds `record_fingerprint`.
- **Incremental reconciliation (`DB-001`):** `reconcile_all()` diffs desired unreviewed rows against stored `reviewed=0` rows by key and SHA-256 fingerprint, leaving unchanged rows untouched (`reconciliation_id` and `updated_at` preserved), treating cross-invoice reviewed links as linked, and returning `write_stats` (`inserted`, `updated`, `deleted`, `unchanged`, `elapsed_ms`).
- **Database diagnostics & maintenance (`DB-002`–`DB-006`):** Added `core/db_maintenance_service.py`, `ui/db_diagnostics.py` (**Database Diagnostics** sidebar page), and `scripts/db_baseline.py` CLI covering per-table rows, payload JSON byte audit (including legacy `sales_fact_lines`), WAL checkpoint, online backup, disk-preflighted `VACUUM`, integrity/FK checks, and `EXPLAIN QUERY PLAN` timings.
- **Unified migrations:** Consolidated migrations `002`–`007` into a single runner in `core/database.py` using SQLite's online backup API (`conn.backup()`) instead of `shutil.copy2` on WAL databases, skipping backup/`VACUUM` on empty fresh databases.
- **SAP Cleaner & chunked import parity:** Added cross-chunk post-pass in `core/import_service.py` so `A/R Credit Memo` `Export` reclassification and duplicate `(invoice_no, product_code, serial_batch_no)` flags match full-batch runs; added `format="mixed"` date parsing and finite-number masking in `cleaner/sap_sales_cleaner.py`; checked SHA-256 duplicate before parsing non-SAP files; removed redundant `clean_dataframe(frame.head(2))` call.
- **UI, caching, security & launcher hardening:** Cached `initialise_database()` with `@st.cache_resource`; keyed Sales Explorer caches on `DATABASE_PATH` and cached top KPI queries; cleared Sales Explorer caches on batch void/restore; triggered `st.rerun()` after non-duplicate imports; paginated and void-filtered reconciliation display; neutralized CSV formula injection (`CWE-1236`); escaped SQL `LIKE` wildcards (`ESCAPE '\'`); rejected binary OLE2/ZIP `.xls` in `sap_unicode_parser.py`; made `chardet` optional in `delimited_importer.py`; blocked DB folders inside `PROJECT_DIR`; skipped `pip install` in `run_windows.bat` when dependencies are already satisfied (`--update-deps` flag added).
- **Tests:** Fixed unclosed SQLite handle in `tests/test_v020_core.py` and added `tests/test_v0312_reliability.py`.

## v0.3.11 – SQLite storage optimisation

### Added / changed
- Removes the duplicate `source_payload_json` column from `cleaned_sales_fact_lines`; original SAP Item-wise Sales JSON remains stored in `raw_source_rows.payload_json`.
- Keeps `source_raw_row_id` on each cleaned fact so the original source record remains traceable.
- Updates streaming SAP import and manual cleaner reprocessing so new/rewritten cleaned facts store structured cleaned values and cleaner version, not another full source JSON payload.
- Adds migration `006_v0311_remove_duplicate_cleaned_payload`, rebuilding the cleaned fact table while retaining its existing structured columns and indexes.
- Adds a free-disk preflight (minimum 2.2× current main DB file size) and a consistent SQLite online backup named `*_pre_v0311_YYYYMMDD_HHMMSS.db` before the table rebuild.
- Verifies cleaned and raw row counts, runs `PRAGMA foreign_key_check` and `PRAGMA integrity_check`, then runs `VACUUM` to compact the database.
- Retains raw source rows, validation rows, source batches, the private cleaner profile and the configured database location.
- Retains the v0.3.8 Windows Python 3.15 virtual-environment launcher.

### Validation status
- Python compilation and automated tests: passed (40 tests).
- Synthetic legacy-schema migration test: passed.
- Live production database migration and Windows launcher: not yet verified; follow `docs/UPGRADE_GUIDE-v0.3.11.md` and retain the pre-migration backup until application checks are complete.

### Scope / limitations
- This release removes duplicate JSON specifically from `cleaned_sales_fact_lines`. It does not remove payload columns from other source tables.
- Reconciliation logic is not converted to incremental processing in this release.
- Actual disk savings must be measured after the user's production database migration; the audit's JSON byte totals are not a guaranteed final file-size reduction.


## v0.3.10 – Sales Explorer analytics and Transit Insurance defaults
- Retains the v0.3.8 Python 3.15 virtual-environment launcher; does not use the v0.3.9 global-Python/no-venv approach.
- Fixes KPI value clipping in Sales Data Explorer and Transit Insurance with responsive metric text wrapping.
- Sets Transit Insurance Sum Insured basis to Total Amount (Incl. GST) by default; Invoice + 10% remains enabled by default.
- Adds UOM-aware quantity KPIs in Sales Data Explorer; unlike units are never summed together.
- Adds Month-on-Month and Year-on-Year sales comparisons with absolute and percentage change; quantity comparisons are grouped by UOM.
- Adds Top 5 / Top 10 selection for Top Product Families.
- Replaces default charts with Plotly charts using Indian number grouping on numeric axes, data labels and hover values.
- No database migration is introduced; stored sales values and database location remain unchanged.


## v0.3.8 – Windows launcher verification compatibility
- Removes inline `python -c` checks that triggered `Access is denied` on the target Windows setup.
- Validates the existing environment using `python --version` output.
- Validates package consistency with `python -m pip check`.
- Validates Streamlit with `python -m streamlit --version` before launching.
- Retains explicit Python 3.15 selection and pip bootstrap through global pip's `--python` option.

## v0.3.7 – Python 3.15 Windows launcher
- Explicitly selects Python 3.15; no silent fallback to another Python version.
- Creates `.venv` with `--without-pip` to avoid the failing `ensurepip` bootstrap path observed on the target PC.
- Uses the global Python 3.15 pip and pip's `--python` option to bootstrap pip into the virtual environment.
- Reuses a valid Python 3.15 environment and recreates an invalid or mismatched environment.
- Verifies pip and required package imports before launching Streamlit.
- Adds stage-specific error messages while preserving the existing database location and application code/data separation.


## v0.3.6 – Indian numbering system display
- Applies Indian comma grouping (e.g. 1,23,45,678.00) to numeric values in application data tables.
- Displays monetary KPI values in lakh/crore units alongside the exact Indian-grouped value.
- Applies Indian grouping to record counts, import progress, cleaner summaries and operational KPI values.
- Formatting is presentation-only; SQLite values, calculations, exports and source records remain unchanged.

## v0.3.5 – Transit Insurance Marketing exclusion
- Excludes records classified as `Marketing` from Domestic, Export and Inter-Branch Transit Insurance monthly summaries.
- Retains the existing exclusion of `Bank Charges`; Sample sales remain included unless classified as Marketing.
- Uses the existing cleaner-generated `sale_category` field; no new classification logic or database migration.
