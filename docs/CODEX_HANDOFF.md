# Codex handoff — Trade Intelligence v0.3.4

## Baseline and constraints

- Current baseline: v0.3.4.
- Platform: Windows, Python, Streamlit and SQLite.
- Keep the SQLite database in its existing private location.
- Never delete, reset or rewrite raw source rows.
- Keep raw payloads and cleaner-derived facts/validations separate.
- Keep company-specific cleaner values in the private database-folder profile; never commit that profile or its contents.
- Keep invoice ↔ IRM allocations many-to-many.
- Use synthetic data only in tests and public repository examples.
- Do not push to GitHub unless explicitly instructed.

## v0.3.4 importer changes

- SAP Unicode text exports are streamed using `iter_sap_unicode_chunks` in `importers/sap_unicode_parser.py`.
- SAP Item-wise Sales accepts 49 columns or 51 columns (the latter adds Sales Manager Code and Sales Manager Name). The first `#` marker is stripped from `Document Type`.
- Default chunk size: 25,000 data rows.
- The application hashes the upload in fixed-size blocks, does not call `UploadedFile.getvalue()`, and shows chunk progress.
- Existing SAP Sales Cleaner v7 Faster `clean_dataframe` and private profile are reused without a new classification engine.
- Each chunk is written to raw source rows and cleaner-backed fact/validation tables in one transaction.
- In-file, cross-chunk, prior-batch and exact-file duplicate checks remain in place. A failed import is rolled back as a whole.
- `normalization_runs` and `audit_events` record the in-import cleaner operation.
- No database migration was added.

## Current benchmark and tests

A synthetic UTF-16 LE tab-delimited file with 49 columns, 195,999 rows and a size of 174.44 MB was imported in 8 chunks. Verified counts were 195,999 raw rows, 195,999 cleaned fact rows and 195,999 validation rows. Elapsed time was 42.89 seconds in the current test container. This is not a production-PC performance guarantee.

Run the test suite from the project root:

```powershell
python -m unittest discover -s tests -v
```

The v0.3.4 regression suite covers streaming chunk parsing, `#` header normalization, 49-column validation, idempotent file hashing, within-chunk and cross-chunk duplicate detection, prior-batch overlap, atomic rollback, raw payload preservation, cleaner result persistence and reuse of the parser by the standalone cleaner.

## Next checks

- Test with an actual SAP Item-wise Sales export from the target Windows PC.
- Confirm memory peak and runtime on that PC; the Streamlit upload object itself remains resident while uploaded.
- Verify the SAP profile values are current in the private database folder.
- Validate the cleaner review counts against expected company exception patterns.
- Keep reviewing Transit Insurance's underlying cleaner-backed filters and policy valuation assumptions before using totals for insurance declarations.
