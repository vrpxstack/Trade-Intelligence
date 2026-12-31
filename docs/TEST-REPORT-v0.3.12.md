# Test Report – Trade Intelligence v0.3.12

## Scope
- Migration `007_v0312_reconciliation_and_indexes` (nullable `invoice_id`, partial unique indexes for `NULL` sides, `record_fingerprint`).
- Incremental/idempotent `reconcile_all()` (`DB-001`) with `reviewed=1` protection and cross-invoice manual link handling.
- Database diagnostics, payload JSON byte audit, WAL checkpoint, online backup, disk-preflighted compaction, and query-plan baseline (`DB-002`–`DB-006`).
- Unified migration runner using `conn.backup()` (skipping backup/`VACUUM` on empty fresh DBs).
- Cross-chunk SAP Sales Cleaner parity, mixed-format date parsing, finite-number masking, escaped SQL `LIKE` wildcards, CSV formula sanitization, binary `.xls`/ZIP rejection, optional `chardet`, repo-boundary guard on DB folder, and offline-first `run_windows.bat`.

## Automated checks (Python 3.15.2, Windows)
- `py -B -m compileall -q app.py config.py cleaner core importers scripts ui tests`: **PASS** (`COMPILE_EXIT=0`).
- `py -B -m unittest discover -s tests -v`: **45 passed, 0 failed, 2 errors, 1 skipped** (48 tests total):
  - `test_v0312_reliability`: **7 passed, 1 skipped** (`plotly` not installed in system Python).
  - `test_v020_core`: **6/6 passed** (WinError 32 unclosed-handle failure fixed).
  - `test_v021_import_integrity` & `test_v033_streaming_sap_import`: **17/17 passed** (no longer fail when `chardet` is absent).
  - `test_v0310_chart_formatting`: **2 errors** (`ModuleNotFoundError: No module named 'plotly'` in system Python; no `.venv/` present).
- `py -B -m scripts.db_baseline --db <synthetic smoke.db>`: **PASS** (`CLI_EXIT=0`, 11 tables audited, 46 indexes, `Integrity OK: True`, `FK errors: 0`). Confirmed `sales_product_prefix_search` uses `idx_clean_sales_product_nocase` with `ESCAPE '\'`.

## Not verified in this environment
- Live Streamlit UI runtime (`streamlit`, `chardet`, and `plotly` are not installed in system Python; no `.venv/` exists in the workspace).
- `requirements.txt` exact version pinning (awaits `.venv\Scripts\python.exe -m pip freeze` from the target Windows PC).
- Live production database migration and `run_windows.bat` execution — follow `docs/UPGRADE_GUIDE-v0.3.12.md` against a **copy** of the live database first.
