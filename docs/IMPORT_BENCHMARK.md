# v0.3.4 SAP Import Investigation & Benchmark

## v0.3.2 code-level diagnosis

The v0.3.2 Streamlit import button called `uploaded.getvalue()`, making a complete byte copy of the 174 MB upload available to the import service. The SAP parser then:

1. Decoded the complete byte string into another full-size Unicode string.
2. Split the text into line objects and passed the complete text through `csv.reader`.
3. Materialized all parsed rows in a Python list, then created a second non-empty-row list.
4. Built a full pandas DataFrame from all rows.
5. Iterated the DataFrame row by row, creating dictionaries and a second full `records` list.
6. Scanned historical raw rows and built Python dictionaries of fingerprints before writing the import.

These are confirmed implementation characteristics in v0.3.2 source code. For the reported 174.52 MB upload, they produce several overlapping representations of the same data and perform all work synchronously in the Streamlit request. The UI had no chunk-level progress callback. This is a concrete code-level explanation for the apparent non-response and high memory pressure.

The source ZIP did not contain the production `.xls` file, a production SQLite database or an application log from the affected Windows PC. Therefore a machine-specific out-of-memory termination or a particular parser exception cannot be proven from this package alone. The implementation-level memory amplification and lack of progress are confirmed.

## v0.3.4 implementation

- Reads SAP text exports incrementally through a UTF-16/tab-delimited `csv.reader`.
- Hashes the uploaded file in fixed-size binary blocks.
- Uses 25,000 data rows per DataFrame chunk.
- Accepts 49-column legacy exports and 51-column exports with appended Sales Manager Code and Sales Manager Name fields and normalizes the leading `#` header marker.
- Runs the existing SAP Sales Cleaner v7 Faster `clean_dataframe` function and the private classification profile on every chunk.
- Bulk-inserts raw payloads, cleaned facts and row-level validation results into the existing SQLite tables.
- Uses temporary SQLite fingerprint tables for duplicate checks across chunks and against prior active batches.
- Wraps the batch, raw rows, cleaned rows, validation rows and audit records in one transaction/savepoint. Failure rolls back the new import.
- Preserves earlier batches and does not add a database migration.
- Clears Sales Explorer query caches after a successful SAP Item-wise Sales import; Transit Insurance reads the same committed cleaned SQLite facts.

The standalone cleaner's SAP text reader now delegates to this same streaming parser. Its public `read_source()` API still returns a complete DataFrame for the standalone spreadsheet workflow; the application importer uses the iterator directly.

## Large-file benchmark

The benchmark file was synthetic, with the same reported structural properties and a similar size. It was generated specifically for this test and contained no company or customer data.

| Measure | Verified result |
|---|---:|
| File format | UTF-16 LE, tab-delimited text, `.xls` extension |
| Columns | 49 |
| Data rows | 195,999 |
| File size | 174,440,016 bytes (174.44 MB decimal) |
| Chunk size | 25,000 rows |
| Chunks processed | 8 |
| End-to-end import time | 42.89 seconds |
| Raw source rows committed | 195,999 |
| Cleaned fact rows committed | 195,999 |
| Validation rows committed | 195,999 |
| Batch status | `IMPORTED` |
| Peak process RSS in benchmark subprocess | 719,064 KB (about 702 MiB) |
| Resulting synthetic SQLite database size | 640,073,728 bytes |

The import completed with 195,999 raw, cleaned and validation records. The Transit Insurance service returned 195,999 domestic lines for `2026-12`, with Amount of 19,599,900 and Total Amount of 23,127,882. Sales Analytics returned the same line count and totals. No export or inter-branch rows were present in this synthetic fixture.

The database is larger than the source file because the existing design stores the source payload in the raw layer and also retains `source_payload_json` in the cleaner-backed fact layer, in addition to SQLite indexes. This follows the v0.3.2 normalization design and was not changed in this release.

## Regression verification

- 33 automated tests pass with `python -m unittest discover -s tests -v`.
- All 25 Python files compile.
- Tests cover 49-column validation, `#` header normalization, chunk boundaries, exact-file re-import, duplicates within and across chunks, prior-batch overlap, rollback, cleaner classifications, GST corrections, cleaned/validation persistence, legacy normalization idempotency and standalone cleaner parser reuse.
- The benchmark used the same import path and a fresh SQLite database initialized from the application's existing migrations.

## Limits of verification

- The 174.44 MB benchmark was run in the current Linux test container, not on the target Windows PC.
- The actual company SAP file and the existing production database were not included in the ZIP. The benchmark cannot certify unusual production rows, a PC-specific memory limit, or the exact database size on the target machine.
- No schema migration was added. Compatibility is based on the v0.3.2 schema/migration definitions and a fresh test database initialized using those same migrations. A backup of the existing private database is still recommended before replacing the application code.
