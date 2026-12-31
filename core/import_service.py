import hashlib
import json
import re
import time

import pandas as pd

from importers.sap_unicode_parser import iter_sap_unicode_chunks, parse_sap_unicode_xls
from importers.workbook_importer import parse_xlsx, REQUIRED_HEADERS
from importers.delimited_importer import parse_delimited_file
from core.database import get_connection
from core.parsing_utils import db_value as _db_value
from cleaner.sap_sales_cleaner import clean_dataframe, SAP_CLEANER_VERSION
from cleaner.profile import load_cleaner_profile

SAP_TYPES = {"SAP Item-wise Sales", "SAP Export Sales"}
XLSX_TYPES = {"EDIS Shipping Bills", "IRM Report"}
ALL_TYPES = SAP_TYPES | XLSX_TYPES | {"Utilization Report"}
DEFAULT_CHUNK_SIZE = 25_000


def _canonical(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value).strip()).casefold()


def _record_key(source_type, payload):
    fields = {
        "SAP Item-wise Sales": ["Invoice No", "Line Num", "Code", "Serial/Batch No."],
        "SAP Export Sales": ["Invoice No", "Invoice Date", "Party Name"],
        "EDIS Shipping Bills": ["Shipping Bill No", "Shipping Bill Date", "Invoice No"],
        "IRM Report": ["Reference No"],
        "Utilization Report": ["TRRACS #", "Shipping Bill #", "Invoice No", "Invoice Serial No", "Realization Date", "Realized Amount", "Realized CurrencyCode"],
    }[source_type]
    values = [_canonical(payload.get(f)) for f in fields]
    if not any(values) or (source_type != "IRM Report" and not values[0]):
        return None
    if source_type == "SAP Item-wise Sales" and not values[1]:
        return None
    return hashlib.sha256((source_type + "\x1f" + "\x1f".join(values)).encode("utf-8")).hexdigest()


def _validate_source_frame(source_type, frame):
    if source_type in SAP_TYPES:
        missing = sorted(h for h in REQUIRED_HEADERS[source_type] if h not in frame.columns)
        if missing:
            raise ValueError(f"This file does not match '{source_type}'. Missing required headers: {', '.join(missing)}")
    return frame


def _parse(source_type, file_name, file_bytes):
    extension = file_name.lower().rsplit(".", 1)[-1] if "." in file_name else ""
    if source_type in SAP_TYPES:
        if extension != "xls":
            raise ValueError(f"{source_type} requires the SAP Unicode text export saved with an .xls extension.")
        df, meta = parse_sap_unicode_xls(file_bytes)
        _validate_source_frame(source_type, df)
        return df, meta | {"required_headers_validated": sorted(REQUIRED_HEADERS[source_type])}
    if source_type == "Utilization Report":
        if extension == "xlsx":
            return parse_xlsx(file_bytes, source_type)
        if extension in {"csv", "txt"}:
            df, meta = parse_delimited_file(file_bytes)
            missing = sorted(h for h in REQUIRED_HEADERS[source_type] if h not in df.columns)
            if missing:
                raise ValueError(f"This file does not match 'Utilization Report'. Missing required headers: {', '.join(missing)}")
            return df, meta | {"required_headers_validated": sorted(REQUIRED_HEADERS[source_type])}
        raise ValueError("Utilization Report accepts .xlsx, .csv or .txt files.")
    if source_type in XLSX_TYPES:
        if extension != "xlsx":
            raise ValueError(f"{source_type} requires an .xlsx workbook.")
        return parse_xlsx(file_bytes, source_type)
    raise ValueError(f"Unsupported source type: {source_type}")


def _payloads(frame):
    # Retain text as strings, normalize true numeric null/NaN scalars without dropping literal "nan" text.
    for record in frame.to_dict(orient="records"):
        payload = {}
        for key, value in record.items():
            if value is None or (not isinstance(value, str) and pd.isna(value)):
                payload[str(key)] = None
            else:
                payload[str(key)] = str(value)
        yield payload


def _reconcile_chunked_sales_batch(conn, batch_id):
    """Apply cross-chunk cleaner rules that depend on the full SAP Item-wise Sales batch.

    Chunk-by-chunk cleaning cannot see rows in other chunks for:
    1) A/R Credit Memo Export reclassification from the customer's Export invoices.
    2) Duplicate (Invoice No, Code, Serial/Batch No.) flagging across chunk boundaries.
    """
    conn.execute(
        """UPDATE cleaned_sales_fact_lines
           SET sale_type = 'Export'
           WHERE source_batch_id = ?
             AND LOWER(TRIM(COALESCE(document_type, ''))) = 'a/r credit memo'
             AND TRIM(COALESCE(sale_type, '')) != 'Export'
             AND TRIM(COALESCE(party_code, '')) IN (
                 SELECT DISTINCT TRIM(party_code)
                 FROM cleaned_sales_fact_lines
                 WHERE source_batch_id = ?
                   AND sale_type = 'Export'
                   AND TRIM(COALESCE(party_code, '')) != ''
             )""",
        (batch_id, batch_id),
    )

    dup_note = "Duplicate invoice/code/batch combination retained"
    conn.execute(
        """WITH dup_keys AS (
               SELECT COALESCE(invoice_no, '') AS inv,
                      COALESCE(product_code, '') AS prod,
                      COALESCE(serial_batch_no, '') AS lot
               FROM cleaned_sales_validation
               WHERE source_batch_id = ?
               GROUP BY COALESCE(invoice_no, ''), COALESCE(product_code, ''), COALESCE(serial_batch_no, '')
               HAVING COUNT(*) > 1
           )
           UPDATE cleaned_sales_validation
           SET duplicate_invoice_item = 1,
               validation_status = 'Review',
               validation_details = CASE
                   WHEN COALESCE(validation_details, '') LIKE '%' || ? || '%' THEN validation_details
                   WHEN TRIM(COALESCE(validation_details, '')) = '' THEN ?
                   ELSE validation_details || '; ' || ?
               END
           WHERE source_batch_id = ?
             AND duplicate_invoice_item = 0
             AND EXISTS (
                 SELECT 1 FROM dup_keys d
                 WHERE d.inv = COALESCE(cleaned_sales_validation.invoice_no, '')
                   AND d.prod = COALESCE(cleaned_sales_validation.product_code, '')
                   AND d.lot = COALESCE(cleaned_sales_validation.serial_batch_no, '')
             )""",
        (batch_id, dup_note, dup_note, dup_note, batch_id),
    )
    counts = conn.execute(
        """SELECT
               SUM(CASE WHEN validation_status = 'Review' THEN 1 ELSE 0 END) AS reviews,
               SUM(CASE WHEN duplicate_invoice_item = 1 THEN 1 ELSE 0 END) AS dups
           FROM cleaned_sales_validation
           WHERE source_batch_id = ?""",
        (batch_id,),
    ).fetchone()
    return int(counts["reviews"] or 0), int(counts["dups"] or 0)


def _insert_batch_rows(conn, batch_id, start_row, rows):
    payload_jsons = [
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        for payload in rows
    ]
    values = [
        (batch_id, start_row + offset, payload_json)
        for offset, payload_json in enumerate(payload_jsons)
    ]
    conn.executemany(
        "INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
        values,
    )
    return payload_jsons


def _persist_cleaned_chunk(conn, batch_id, start_row, payload_jsons, cleaned, validation):
    """Persist the SAP Cleaner output separately from immutable raw rows."""
    raw_refs = conn.execute(
        """SELECT raw_row_id,source_row_number
           FROM raw_source_rows
           WHERE batch_id=? AND source_row_number BETWEEN ? AND ?
           ORDER BY source_row_number""",
        (batch_id, start_row, start_row + len(payload_jsons) - 1),
    ).fetchall()
    if len(raw_refs) != len(payload_jsons) or len(cleaned) != len(payload_jsons) or len(validation) != len(payload_jsons):
        raise RuntimeError("Raw and cleaned SAP chunk row counts do not agree. The import will be rolled back.")

    fact_columns = [
        "source_raw_row_id", "source_batch_id", "document_type", "party_code", "party_name",
        "sale_classification", "branch", "invoice_no", "sale_type", "sale_nature", "sale_category",
        "invoice_date", "invoice_month", "product_code", "product_family", "hsn_code", "serial_batch_no",
        "quantity", "uom", "line_amount", "cgst_amount", "cgst_rate", "sgst_amount", "sgst_rate",
        "igst_amount", "igst_rate", "total_gst_rate", "total_amount", "division", "ar_credit_memo",
        "cleaner_version",
    ]
    fact_source_columns = [
        "Document Type", "Party Code", "Party Name", "Sale Classification", "Branch", "Invoice No",
        "Sale Type", "Sale Nature", "Sale Category", "Invoice Date", "Invoice Month", "Code", "Family",
        "HSNcode", "Serial/Batch No.", "Quantity", "UOM", "Amount", "CGSTAmt", "CGSTRate",
        "SGSTAmt", "SGSTRate", "IGSTAmt", "IGSTRate", "Total GST Rate", "Total Amount", "Division",
        "AR Credit Memo No & dt",
    ]
    fact_values = []
    for raw_ref, record, payload_json in zip(
        raw_refs, cleaned.to_dict(orient="records"), payload_jsons
    ):
        values = [raw_ref["raw_row_id"], batch_id]
        values.extend(_db_value(record.get(col)) for col in fact_source_columns)
        values.append(SAP_CLEANER_VERSION)
        fact_values.append(values)

    conn.executemany(
        f"INSERT INTO cleaned_sales_fact_lines ({','.join(fact_columns)}) VALUES ({','.join('?' for _ in fact_columns)})",
        fact_values,
    )

    validation_columns = [
        "source_raw_row_id", "source_batch_id", "source_excel_row", "invoice_no", "invoice_date",
        "party_code", "product_code", "serial_batch_no", "cgst_validation", "sgst_validation",
        "igst_validation", "validation_status", "validation_details", "duplicate_invoice_item",
        "reconciliation_difference", "original_cgst_rate", "original_sgst_rate", "original_igst_rate",
        "cleaner_version",
    ]
    validation_source_columns = [
        "Source Excel Row", "Invoice No", "Invoice Date", "Party Code", "Code", "Serial/Batch No.",
        "CGST Validation", "SGST Validation", "IGST Validation", "Validation Status",
        "Validation Details", "Duplicate Invoice/Item", "Reconciliation Difference",
        "Original CGSTRate", "Original SGSTRate", "Original IGSTRate",
    ]
    validation_values = []
    for raw_ref, record in zip(raw_refs, validation.to_dict(orient="records")):
        values = [raw_ref["raw_row_id"], batch_id]
        values.extend(_db_value(record.get(col)) for col in validation_source_columns)
        values.append(SAP_CLEANER_VERSION)
        validation_values.append(values)

    conn.executemany(
        f"INSERT INTO cleaned_sales_validation ({','.join(validation_columns)}) VALUES ({','.join('?' for _ in validation_columns)})",
        validation_values,
    )
    reviews = int(validation["Validation Status"].eq("Review").sum())
    duplicate_lines = int(validation["Duplicate Invoice/Item"].fillna(False).astype(bool).sum())
    return reviews, duplicate_lines


def _import_sap_file(source_type, file_name, uploaded_file, digest, chunksize, progress_callback=None, total_rows_estimate=None):
    start = time.monotonic()
    duplicate_count = 0
    accepted_count = rejected_count = 0
    cleaner_review_count = cleaner_duplicate_line_count = 0
    rows_seen = 0
    header_columns = None
    metadata = {}
    preview_frames = []
    profile = load_cleaner_profile() if source_type == "SAP Item-wise Sales" else None

    # Hash and parse from the Streamlit UploadedFile in bounded memory. SHA256
    # is computed from a prior streaming pass over the upload's seekable handle.
    uploaded_file.seek(0)
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT batch_id,row_count FROM source_batches WHERE source_type=? AND file_sha256=?",
            (source_type, digest),
        ).fetchone()
        if existing:
            return {
                "duplicate": True, "batch_id": existing["batch_id"], "rows": existing["row_count"],
                "accepted": 0, "rejected": 0, "duplicates": existing["row_count"],
                "columns": [], "metadata": {"duplicate_file": True}, "preview": pd.DataFrame(),
            }

        # Stage this import inside a single transaction. No incomplete source batch
        # can remain visible: any parse/validation/write exception rolls back the
        # batch and all its raw rows.
        conn.execute("SAVEPOINT sap_import")
        try:
            cur = conn.execute(
                "INSERT INTO source_batches(source_type,file_name,file_sha256,row_count,status,notes) VALUES(?,?,?,?,?,?)",
                (source_type, file_name, digest, 0, "IMPORTING", json.dumps({"chunk_size": chunksize})),
            )
            batch_id = cur.lastrowid

            conn.execute("CREATE TEMP TABLE IF NOT EXISTS ti_existing_fingerprints (record_key TEXT PRIMARY KEY, batch_id INTEGER, source_row_number INTEGER)")
            conn.execute("DELETE FROM ti_existing_fingerprints")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS ti_current_fingerprints (record_key TEXT PRIMARY KEY, source_row_number INTEGER)")
            conn.execute("DELETE FROM ti_current_fingerprints")
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS ti_chunk_fingerprints (record_key TEXT PRIMARY KEY, source_row_number INTEGER)")
            conn.execute("DELETE FROM ti_chunk_fingerprints")
            prior_rows = conn.execute(
                """SELECT r.source_row_number,r.payload_json,b.batch_id
                   FROM raw_source_rows r
                   JOIN source_batches b ON b.batch_id=r.batch_id
                   WHERE b.source_type=? AND b.status!='VOIDED'""",
                (source_type,),
            )
            fingerprint_buffer = []
            for old in prior_rows:
                try:
                    old_payload = json.loads(old["payload_json"])
                except (TypeError, json.JSONDecodeError):
                    continue
                old_key = _record_key(source_type, old_payload)
                if old_key:
                    fingerprint_buffer.append((old_key, old["batch_id"], old["source_row_number"]))
                    if len(fingerprint_buffer) >= 5000:
                        conn.executemany(
                            "INSERT OR IGNORE INTO ti_existing_fingerprints(record_key,batch_id,source_row_number) VALUES(?,?,?)",
                            fingerprint_buffer,
                        )
                        fingerprint_buffer.clear()
            if fingerprint_buffer:
                conn.executemany(
                    "INSERT OR IGNORE INTO ti_existing_fingerprints(record_key,batch_id,source_row_number) VALUES(?,?,?)",
                    fingerprint_buffer,
                )

            for chunk_index, (frame, chunk_meta) in enumerate(
                iter_sap_unicode_chunks(
                    uploaded_file,
                    chunksize=chunksize,
                    expected_columns=(49, 51) if source_type == "SAP Item-wise Sales" else None,
                ),
                start=1,
            ):
                if header_columns is None:
                    header_columns = list(frame.columns)
                    required_missing = sorted(REQUIRED_HEADERS[source_type] - set(header_columns))
                    if required_missing:
                        raise ValueError(
                            f"This file does not match '{source_type}'. Missing required headers: "
                            + ", ".join(required_missing)
                        )
                elif list(frame.columns) != header_columns:
                    raise ValueError("SAP parser returned inconsistent columns between chunks.")

                cleaned = validation = None
                if source_type == "SAP Item-wise Sales":
                    # Apply the exact saved v7 cleaner to each chunk. Cleaned facts
                    # and validation are persisted separately; source payloads remain
                    # immutable in raw_source_rows.
                    cleaned, validation = clean_dataframe(frame.copy(), profile)
                    validation["Source Excel Row"] = validation["Source Excel Row"] + rows_seen

                # SAP streaming parser emits string-only frames (including blanks),
                # so avoid a Python-level per-cell stringify/null scan. This is
                # equivalent to the legacy payload conversion for this source.
                payloads = frame.to_dict(orient="records")
                chunk_start = rows_seen + 1
                rows_seen += len(payloads)
                key_rows = []
                for offset, payload in enumerate(payloads):
                    key = _record_key(source_type, payload)
                    if key:
                        key_rows.append((key, chunk_start + offset))

                if key_rows:
                    conn.execute("DELETE FROM ti_chunk_fingerprints")
                    # Reject duplicates within the chunk before staging.
                    seen_chunk = set()
                    repeated_row = None
                    for key, row_no in key_rows:
                        if key in seen_chunk:
                            repeated_row = row_no
                            break
                        seen_chunk.add(key)
                    if repeated_row is not None:
                        duplicate_count += 1
                        rejected_count += 1
                        raise ValueError(
                            f"Duplicate business record detected within this file at data row {repeated_row}. "
                            "The whole import was rolled back; no partial batch was saved."
                        )

                    conn.executemany(
                        "INSERT INTO ti_chunk_fingerprints(record_key,source_row_number) VALUES(?,?)",
                        key_rows,
                    )
                    before_total = conn.execute("SELECT COUNT(*) FROM ti_current_fingerprints").fetchone()[0]
                    conn.executemany(
                        "INSERT OR IGNORE INTO ti_current_fingerprints(record_key,source_row_number) VALUES(?,?)",
                        key_rows,
                    )
                    after_total = conn.execute("SELECT COUNT(*) FROM ti_current_fingerprints").fetchone()[0]
                    if after_total - before_total < len(key_rows):
                        cross_chunk = conn.execute(
                            """SELECT c.source_row_number AS new_row_no,p.source_row_number AS first_row_no
                               FROM ti_chunk_fingerprints c
                               JOIN ti_current_fingerprints p ON p.record_key=c.record_key
                               WHERE p.source_row_number < c.source_row_number
                               ORDER BY c.source_row_number LIMIT 1"""
                        ).fetchone()
                        duplicate_count += 1
                        rejected_count += 1
                        raise ValueError(
                            f"Duplicate business record detected within this file at data row "
                            f"{cross_chunk['new_row_no'] if cross_chunk else rows_seen}. "
                            "The whole import was rolled back; no partial batch was saved."
                        )

                    overlap = conn.execute(
                        """SELECT c.source_row_number AS new_row_no,
                                  e.batch_id AS old_batch_id,
                                  e.source_row_number AS old_row_no
                           FROM ti_chunk_fingerprints c
                           JOIN ti_existing_fingerprints e ON e.record_key=c.record_key
                           ORDER BY c.source_row_number LIMIT 1"""
                    ).fetchone()
                    if overlap:
                        duplicate_count += 1
                        rejected_count += 1
                        raise ValueError(
                            f"Import stopped: SAP row {overlap['new_row_no']} overlaps earlier active "
                            f"batch #{overlap['old_batch_id']}, row {overlap['old_row_no']}. "
                            "The whole import was rolled back; no partial batch was saved."
                        )

                row_start = rows_seen - len(payloads) + 1
                payload_jsons = _insert_batch_rows(conn, batch_id, row_start, payloads)
                if source_type == "SAP Item-wise Sales":
                    reviews, duplicate_lines = _persist_cleaned_chunk(
                        conn, batch_id, row_start, payload_jsons, cleaned, validation
                    )
                    cleaner_review_count += reviews
                    cleaner_duplicate_line_count += duplicate_lines
                accepted_count += len(payloads)
                if len(preview_frames) == 0:
                    preview_frames.append(frame.head(10).copy())
                metadata = chunk_meta | {
                    "expected_columns": "49 or 51" if source_type == "SAP Item-wise Sales" else len(header_columns),
                    "required_headers_validated": sorted(REQUIRED_HEADERS[source_type]),
                    "chunks_processed": chunk_index,
                    "rows_processed": rows_seen,
                    "chunk_size": chunksize,
                }
                if progress_callback:
                    progress_callback({
                        "stage": "Importing SAP rows",
                        "processed": rows_seen,
                        "total": total_rows_estimate,
                        "accepted": accepted_count,
                        "rejected": rejected_count,
                        "duplicates": duplicate_count,
                    })

            if rows_seen == 0:
                raise ValueError("No data rows were found after the SAP header.")
            if source_type == "SAP Item-wise Sales":
                cleaner_review_count, cleaner_duplicate_line_count = _reconcile_chunked_sales_batch(conn, batch_id)
            metadata.update({
                "accepted_rows": accepted_count,
                "rejected_rows": rejected_count,
                "duplicate_rows": duplicate_count,
                "cleaner_version": SAP_CLEANER_VERSION if source_type == "SAP Item-wise Sales" else None,
                "cleaner_review_rows": cleaner_review_count,
                "cleaner_duplicate_item_rows": cleaner_duplicate_line_count,
                "elapsed_seconds": round(time.monotonic() - start, 2),
            })
            conn.execute(
                "UPDATE source_batches SET row_count=?,status='IMPORTED',notes=? WHERE batch_id=?",
                (accepted_count, json.dumps(metadata, ensure_ascii=False), batch_id),
            )
            if source_type == "SAP Item-wise Sales":
                clean_details = {
                    "cleaner_version": SAP_CLEANER_VERSION,
                    "rows_review": cleaner_review_count,
                    "duplicate_rows": cleaner_duplicate_line_count,
                    "processed_during_import": True,
                }
                conn.execute(
                    """INSERT INTO normalization_runs
                       (batch_id,source_type,rows_seen,rows_normalized,rows_skipped,status,details_json)
                       VALUES(?,?,?,?,?,?,?)""",
                    (batch_id, source_type, accepted_count, accepted_count, 0, "COMPLETED",
                     json.dumps(clean_details, ensure_ascii=False)),
                )
                conn.execute(
                    "INSERT INTO audit_events(entity_type,entity_id,action,reason,after_json) VALUES(?,?,?,?,?)",
                    ("sales_cleaning", str(batch_id), "CLEANED_DURING_IMPORT",
                     f"Processed in {chunksize:,}-row chunks with {SAP_CLEANER_VERSION}; raw source preserved.",
                     json.dumps(clean_details, ensure_ascii=False)),
                )
            conn.execute(
                "INSERT INTO audit_events(entity_type,entity_id,action,reason,after_json) VALUES(?,?,?,?,?)",
                ("source_batch", str(batch_id), "IMPORTED",
                 "Chunked SAP Unicode import; 49/51-column structure and SAP Cleaner v7 checks passed.",
                 json.dumps({"source_type": source_type, "rows": accepted_count, "metadata": metadata}, ensure_ascii=False)),
            )
            conn.execute("RELEASE SAVEPOINT sap_import")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT sap_import")
            conn.execute("RELEASE SAVEPOINT sap_import")
            raise

    return {
        "duplicate": False, "batch_id": batch_id, "rows": accepted_count,
        "accepted": accepted_count, "rejected": rejected_count, "duplicates": duplicate_count,
        "columns": header_columns or [], "metadata": metadata,
        "preview": preview_frames[0] if preview_frames else pd.DataFrame(),
        "elapsed_seconds": round(time.monotonic() - start, 2),
    }


def _hash_uploaded_file(uploaded_file, block_size=8 * 1024 * 1024):
    """Hash an upload in bounded memory and estimate physical text rows."""
    digest = hashlib.sha256()
    uploaded_file.seek(0)
    prefix = uploaded_file.read(4)
    uploaded_file.seek(0)
    if prefix.startswith(b"\xff\xfe"):
        newline_token = b"\n\x00"
    elif prefix.startswith(b"\xfe\xff"):
        newline_token = b"\x00\n"
    else:
        newline_token = b"\n"
    line_count = 0
    carry = b""
    last_tail = b""
    bytes_read = 0
    while True:
        block = uploaded_file.read(block_size)
        if not block:
            break
        digest.update(block)
        bytes_read += len(block)
        data = carry + block
        line_count += data.count(newline_token)
        last_tail = data[-len(newline_token):]
        carry = data[-(len(newline_token) - 1):] if len(newline_token) > 1 else b""
    final_unterminated_row = 1 if bytes_read and not last_tail.endswith(newline_token) else 0
    uploaded_file.seek(0)
    return digest.hexdigest(), max(0, line_count + final_unterminated_row - 1)


def import_file(source_type: str, file_name: str, file_bytes: bytes):
    """Compatibility API used by tests and small in-memory imports."""
    if source_type not in ALL_TYPES:
        raise ValueError(f"Unsupported source type: {source_type}")
    if not file_bytes:
        raise ValueError("The selected file is empty.")
    if source_type in SAP_TYPES:
        import io
        return _import_sap_file(
            source_type, file_name, io.BytesIO(file_bytes), hashlib.sha256(file_bytes).hexdigest(),
            DEFAULT_CHUNK_SIZE,
        )
    digest = hashlib.sha256(file_bytes).hexdigest()
    # Check exact-file duplicate before parsing potentially large XLSX/CSV files.
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT batch_id,row_count FROM source_batches WHERE source_type=? AND file_sha256=?",
            (source_type, digest),
        ).fetchone()
        if existing:
            return {
                "duplicate": True, "batch_id": existing["batch_id"], "rows": existing["row_count"],
                "accepted": 0, "rejected": 0, "duplicates": existing["row_count"],
                "columns": [], "metadata": {"duplicate_file": True}, "preview": pd.DataFrame(),
            }

    df, meta = _parse(source_type, file_name, file_bytes)
    if df.empty:
        raise ValueError("No data rows were found after the header. Nothing was imported.")

    records = []
    seen = {}
    for idx, payload in enumerate(_payloads(df)):
        key = _record_key(source_type, payload)
        if key and key in seen:
            raise ValueError(f"Import stopped: duplicate business record detected within this file at data rows {seen[key]} and {idx+1}. Review the source before importing.")
        if key:
            seen[key] = idx + 1
        records.append((idx + 1, payload, key))

    with get_connection() as conn:
        existing_keys = {}
        prior = conn.execute("SELECT r.source_row_number,r.payload_json,b.batch_id FROM raw_source_rows r JOIN source_batches b ON b.batch_id=r.batch_id WHERE b.source_type=? AND b.status!='VOIDED'", (source_type,))
        for old in prior:
            try:
                old_payload = json.loads(old["payload_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            old_key = _record_key(source_type, old_payload)
            if old_key:
                existing_keys[old_key] = (old["batch_id"], old["source_row_number"])
        overlaps = [(row_no, existing_keys[key]) for row_no, _, key in records if key and key in existing_keys]
        if overlaps:
            examples = "; ".join(f"new row {r} matches batch {b}, row {oldr}" for r, (b, oldr) in overlaps[:5])
            raise ValueError(f"Import stopped: {len(overlaps)} record(s) overlap an earlier active {source_type} batch. No rows were added. Examples: {examples}. Check whether this is a duplicate export or a legitimate correction before proceeding.")
        cur = conn.execute("INSERT INTO source_batches(source_type,file_name,file_sha256,row_count,notes) VALUES(?,?,?,?,?)", (source_type, file_name, digest, len(df), json.dumps(meta, ensure_ascii=False)))
        batch_id = cur.lastrowid
        conn.executemany("INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)", [(batch_id, row_no, json.dumps(payload, ensure_ascii=False)) for row_no, payload, _ in records])
        conn.execute("INSERT INTO audit_events(entity_type,entity_id,action,reason,after_json) VALUES(?,?,?,?,?)", ("source_batch", str(batch_id), "IMPORTED", "Validated source type, required headers and record fingerprints.", json.dumps({"source_type": source_type, "rows": len(df), "metadata": meta}, ensure_ascii=False)))
    return {
        "duplicate": False, "batch_id": batch_id, "rows": len(df),
        "accepted": len(df), "rejected": 0, "duplicates": 0,
        "columns": list(df.columns), "metadata": meta, "preview": df.head(10),
    }


def import_uploaded_file(source_type: str, file_name: str, uploaded_file, chunksize=DEFAULT_CHUNK_SIZE, progress_callback=None):
    """Stream-import an UploadedFile without duplicating the complete file in RAM."""
    if source_type not in ALL_TYPES:
        raise ValueError(f"Unsupported source type: {source_type}")
    if source_type not in SAP_TYPES:
        return import_file(source_type, file_name, uploaded_file.getvalue())
    digest, total_rows_estimate = _hash_uploaded_file(uploaded_file)
    return _import_sap_file(
        source_type, file_name, uploaded_file, digest, chunksize,
        progress_callback, total_rows_estimate,
    )
