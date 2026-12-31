import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import config
from core.database import get_connection, initialise_database
from core.import_service import import_file, _import_sap_file
from core.normalization_service import normalize_sales_batch
from importers.sap_unicode_parser import iter_sap_unicode_chunks


SOURCE_FIELDS = [
    "Document Type", "Party Code", "Party Name", "Branch", "Invoice No", "Invoice Date",
    "Line Num", "Code", "Family", "HSNcode", "Serial/Batch No.", "Quantity", "UOM",
    "Amount", "CGSTAmt", "CGSTRate", "SGSTAmt", "SGSTRate", "IGSTAmt", "IGSTRate",
    "Total Amount", "Division", "AR Credit Memo No & dt", "PARTY ORDER NO", "SO No",
    "SO Date", "PI NO", "PI Date",
]
HEADERS = SOURCE_FIELDS + [f"Extra {i}" for i in range(49 - len(SOURCE_FIELDS))]


def _row(invoice_no, line_num, extra="", overrides=None):
    values = {
        "Document Type": "A/R Invoice", "Party Code": "C-001", "Party Name": "Synthetic Buyer",
        "Branch": "Vadodara", "Invoice No": invoice_no, "Invoice Date": "21-Dec-2026",
        "Line Num": str(line_num), "Code": "P-001", "Family": "Synthetic Family",
        "HSNcode": "90183990", "Serial/Batch No.": f"B-{line_num}", "Quantity": "1",
        "UOM": "Nos", "Amount": "100", "CGSTAmt": "0", "CGSTRate": "0",
        "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "18", "IGSTRate": "18",
        "Total Amount": "118", "Division": "Devices", "AR Credit Memo No & dt": "",
        "PARTY ORDER NO": "PO-001", "SO No": "SO-001", "SO Date": "20-Dec-2026",
        "PI NO": "PI-001", "PI Date": "19-Dec-2026",
    }
    values["Extra 0"] = extra
    if overrides:
        values.update(overrides)
    return [values.get(header, "") for header in HEADERS]


def _sap_bytes(rows):
    body = "\ufeff#" + "\t".join(HEADERS) + "\n"
    body += "\n".join("\t".join(row) for row in rows) + "\n"
    return body.encode("utf-16")


class StreamingSapImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = config.DATABASE_DIR / "test.db"
        (config.DATABASE_DIR / "sap_sales_cleaner_profile.json").write_text(
            json.dumps({
                "interbranch_party_pattern": r"^Advanced MedTech Solutions(?: Pvt Ltd| Private Limited)?$",
                "interbranch_exclusions": ["Advanced MedTech Solutions Pte Limited"],
                "export_invoice_prefixes": ["TI-EXP", "TIS-EX"],
                "sample_customer_names": ["Synthetic Sample Customer"],
                "scrap_code_prefix": "SCP",
                "marketing_code_prefix": "MKT",
            }),
            encoding="utf-8",
        )
        initialise_database()

    def tearDown(self):
        self.temp.cleanup()

    def test_standalone_cleaner_reader_uses_same_sap_text_parser(self):
        from cleaner.sap_sales_cleaner import read_source
        raw = _sap_bytes([_row("INV-1", 1)])
        path = Path(self.temp.name) / "reader-test.xls"
        path.write_bytes(raw)
        frame = read_source(path)
        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.columns[0], "Document Type")
        self.assertEqual(frame.iloc[0]["Invoice No"], "INV-1")

    def test_parser_yields_chunks_and_removes_hash_header_marker(self):
        raw = _sap_bytes([_row("INV-1", 1), _row("INV-2", 2), _row("INV-3", 3)])
        chunks = list(iter_sap_unicode_chunks(io.BytesIO(raw), chunksize=2, expected_columns=49))
        self.assertEqual([len(frame) for frame, _ in chunks], [2, 1])
        self.assertEqual(chunks[0][0].columns[0], "Document Type")
        self.assertEqual(chunks[0][1]["encoding"], "utf-16")
        self.assertEqual(chunks[0][1]["delimiter"], "\t")

    def test_import_bulk_inserts_raw_rows_and_preserves_all_columns(self):
        raw = _sap_bytes([_row("INV-1", 1), _row("INV-2", 2)])
        result = import_file("SAP Item-wise Sales", "synthetic.xls", raw)
        self.assertEqual(result["accepted"], 2)
        self.assertEqual(result["rejected"], 0)
        self.assertEqual(result["duplicates"], 0)
        self.assertEqual(len(result["columns"]), 49)
        with get_connection() as conn:
            batch = conn.execute("SELECT row_count,status,notes FROM source_batches WHERE batch_id=?", (result["batch_id"],)).fetchone()
            raw_rows = conn.execute("SELECT COUNT(*) FROM raw_source_rows WHERE batch_id=?", (result["batch_id"],)).fetchone()[0]
            payload = json.loads(conn.execute("SELECT payload_json FROM raw_source_rows WHERE batch_id=? ORDER BY source_row_number LIMIT 1", (result["batch_id"],)).fetchone()[0])
            clean_count = conn.execute("SELECT COUNT(*) FROM cleaned_sales_fact_lines WHERE source_batch_id=?", (result["batch_id"],)).fetchone()[0]
            validation_rows = conn.execute("SELECT COUNT(*) FROM cleaned_sales_validation WHERE source_batch_id=?", (result["batch_id"],)).fetchone()[0]
            excel_rows = [r[0] for r in conn.execute("SELECT source_excel_row FROM cleaned_sales_validation WHERE source_batch_id=? ORDER BY source_excel_row", (result["batch_id"],))]
            run_count = conn.execute("SELECT COUNT(*) FROM normalization_runs WHERE batch_id=?", (result["batch_id"],)).fetchone()[0]
        self.assertEqual((batch["row_count"], batch["status"], raw_rows), (2, "IMPORTED", 2))
        self.assertIn("Document Type", payload)
        self.assertEqual(len(payload), 49)
        self.assertEqual(json.loads(batch["notes"])["accepted_rows"], 2)
        self.assertEqual((clean_count, validation_rows, excel_rows, run_count), (2, 2, [2, 3], 1))
        normalized = normalize_sales_batch(result["batch_id"])
        self.assertTrue(normalized["already_current"])

    def test_import_applies_existing_cleaner_classifications_and_gst_rules(self):
        row = _row("TI-EXP-007", 1, overrides={
            "Party Name": "Synthetic Sample Customer",
            "Code": "SCP-007",
            "CGSTAmt": "0", "CGSTRate": "9",
            "SGSTAmt": "0", "SGSTRate": "9",
            "IGSTAmt": "0", "IGSTRate": "18",
            "Total Amount": "100",
        })
        result = import_file("SAP Item-wise Sales", "classified.xls", _sap_bytes([row]))
        with get_connection() as conn:
            record = conn.execute(
                """SELECT sale_type,sale_nature,sale_category,cgst_rate,sgst_rate,igst_rate
                   FROM cleaned_sales_fact_lines WHERE source_batch_id=?""",
                (result["batch_id"],),
            ).fetchone()
        self.assertEqual(tuple(record), ("Export", "Sample", "Scrap Sales", 0.0, 0.0, 0.0))

    def test_exact_file_reimport_is_idempotent(self):
        raw = _sap_bytes([_row("INV-1", 1)])
        first = import_file("SAP Item-wise Sales", "first.xls", raw)
        second = import_file("SAP Item-wise Sales", "same-content-different-name.xls", raw)
        self.assertEqual(first["batch_id"], second["batch_id"])
        self.assertTrue(second["duplicate"])
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source_batches").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0], 1)

    def test_duplicate_within_chunk_rolls_back_whole_batch(self):
        raw = _sap_bytes([_row("INV-1", 1), _row("INV-1", 1)])
        with self.assertRaisesRegex(ValueError, "Duplicate business record"):
            import_file("SAP Item-wise Sales", "duplicates.xls", raw)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source_batches").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0], 0)

    def test_duplicate_across_chunk_boundary_rolls_back_whole_batch(self):
        rows = [_row("INV-1", 1), _row("INV-2", 2), _row("INV-1", 1)]
        raw = _sap_bytes(rows)
        with self.assertRaisesRegex(ValueError, "data row 3"):
            _import_sap_file("SAP Item-wise Sales", "boundary.xls", io.BytesIO(raw),
                             hashlib.sha256(raw).hexdigest(), chunksize=2)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source_batches").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0], 0)

    def test_overlap_with_prior_batch_rolls_back_new_batch(self):
        raw = _sap_bytes([_row("INV-1", 1)])
        import_file("SAP Item-wise Sales", "first.xls", raw)
        changed_bytes = raw + b"\n\x00"
        with self.assertRaisesRegex(ValueError, "overlaps earlier active"):
            import_file("SAP Item-wise Sales", "overlap.xls", changed_bytes)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source_batches").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0], 1)

    def test_51_column_export_preserves_sales_manager_fields(self):
        headers_51 = HEADERS + ["Sales Manager Code", "Sales Manager Name"]
        row = _row("INV-51", 1) + ["SM-007", "Synthetic Manager"]
        raw = ("\ufeff#" + "\t".join(headers_51) + "\n" + "\t".join(row) + "\n").encode("utf-16")
        result = import_file("SAP Item-wise Sales", "sap-51.xls", raw)
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(len(result["columns"]), 51)
        with get_connection() as conn:
            payload = json.loads(conn.execute(
                "SELECT payload_json FROM raw_source_rows WHERE batch_id=?", (result["batch_id"],)
            ).fetchone()[0])
        self.assertEqual(payload["Sales Manager Code"], "SM-007")
        self.assertEqual(payload["Sales Manager Name"], "Synthetic Manager")

    def test_wrong_column_count_is_rejected_before_commit(self):
        bad_header = HEADERS[:-1]
        raw = ("\ufeff#" + "\t".join(bad_header) + "\n" + "\t".join(["x"] * len(bad_header)) + "\n").encode("utf-16")
        with self.assertRaisesRegex(ValueError, "expected 49 or 51"):
            import_file("SAP Item-wise Sales", "wrong-width.xls", raw)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM source_batches").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
