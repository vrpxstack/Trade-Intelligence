# Upgrade Guide – Trade Intelligence v0.3.12

## Overview

v0.3.12 is a database, reconciliation, and reliability consolidation release. It fixes the `invoice_id NOT NULL` crash for `UNMATCHED_SHIPPING_BILL` rows, converts `reconcile_all()` to incremental fingerprint-based diffing, fixes cross-chunk SAP Sales Cleaner drift and mixed-format date drops, adds **Database Diagnostics & Maintenance** (`DB-002`–`DB-006`), and hardens CSV export safety and offline launches.

No legacy tables (`sales_fact_lines`, `export_invoices`, `edis_shipping_bills`, `irm_records`, `utilization_records`) or duplicate `source_payload_json` columns are dropped automatically. Measure them first in **Database Diagnostics** or via `python -m scripts.db_baseline`.

## First-launch migration (`007_v0312_reconciliation_and_indexes`)

1. Checks for any existing duplicate `NULL`-sided rows in `invoice_shipping_reconciliation` before modifying the schema.
2. Preflights free disk space (2.2× current main DB size).
3. Takes a consistent SQLite online backup (`*_pre_v0312_YYYYMMDD_HHMMSS.db`) via `conn.backup()` (skipped on brand-new empty DBs).
4. Rebuilds `invoice_shipping_reconciliation` so `invoice_id` is nullable, adds `CHECK (invoice_id IS NOT NULL OR shipping_bill_id IS NOT NULL)`, partial unique indexes for `NULL` sides, and `record_fingerprint`.
5. Verifies row counts, `PRAGMA foreign_key_check`, and `PRAGMA integrity_check`.

## Upgrade steps (Windows)

1. Stop Trade Intelligence completely and test on a **copy** of your live database first.
2. Optionally capture a pre-upgrade baseline:
   ```powershell
   .venv\Scripts\python.exe -m scripts.db_baseline --db "D:\path\to\copy_of_export_intelligence.db" --record
   ```
3. Extract/update the application files while keeping your private database folder and `sap_sales_cleaner_profile.json` outside the repo.
4. Launch with `run_windows.bat` (now skips `pip install` when dependencies are already satisfied; use `run_windows.bat --update-deps` when updating packages online).
5. Open **Database Diagnostics** to confirm sizes, payload audit, integrity check, and query plans.
6. Retain `*_pre_v0312_*.db` until reconciliation, Sales Explorer, and Transit Insurance checks pass.
7. *(Optional follow-up)* Share `.venv\Scripts\python.exe -m pip freeze` to pin exact package versions in `requirements.txt`.
