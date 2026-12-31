# Upgrade Guide – Trade Intelligence v0.3.11

## Important: database migration and compaction

v0.3.11 removes the duplicate `source_payload_json` column from `cleaned_sales_fact_lines`. The original imported SAP Item-wise Sales JSON remains in `raw_source_rows`; each cleaned fact continues to reference its original row using `source_raw_row_id`.

On first launch, the application:
1. Checks available disk space before migration. It recommends free space of at least 2.2 times the current main database file size.
2. Creates a consistent SQLite backup using SQLite's online backup API. The backup is saved next to the database as `*_pre_v0311_YYYYMMDD_HHMMSS.db`.
3. Rebuilds the cleaned fact table without the duplicate JSON payload.
4. Verifies cleaned row counts, raw row counts, foreign keys and SQLite integrity.
5. Runs `VACUUM` to compact the database and reclaim pages released by the removed payloads.

Do not delete the pre-migration backup until the upgraded application and its reports have been checked. The migration does not delete raw source rows or validation records.

## Upgrade steps

1. Close Trade Intelligence completely.
2. Make sure the database folder is available and has sufficient free disk space. For a 768 MB database, allow at least approximately 1.7 GB free; more is preferable.
3. Keep the existing private database folder and `sap_sales_cleaner_profile.json` unchanged.
4. Extract v0.3.11 into a new application folder. Do not overwrite the only copy of the previous release.
5. Reuse the existing working `.venv` only if its interpreter starts successfully from the new folder; otherwise let the v0.3.11 launcher rebuild it.
6. Run `run_windows.bat` and allow the first-launch migration and compaction to finish. Do not close the application or shut down Windows during migration.
7. Verify Sales Explorer, Transit Insurance and export reconciliation, and check that the database row counts are retained.
8. Keep the `*_pre_v0311_*.db` backup until validation is complete.

If migration reports insufficient disk space, it stops before changing the schema. Free disk space and restart. If verification fails, retain the backup and do not delete or replace the database manually; provide the error message for diagnosis.

## Rollback

Close the application. Preserve the migrated database and its backup. To roll back, restore the pre-migration backup as the active database using a separate copy, then run the previous application version against that restored copy. Never overwrite the only copy of either database.
