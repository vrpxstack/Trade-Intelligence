import hashlib
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import pandas as pd

import config
from cleaner.sap_sales_cleaner import clean_dataframe, to_number_series
from core.database import get_connection, initialise_database
from core.db_maintenance_service import (
    checkpoint_wal,
    compact_database,
    create_online_backup,
    get_database_diagnostics,
    measure_query_plans,
    record_diagnostics_snapshot,
    run_integrity_and_fk_check,
)
from core.import_service import _import_sap_file
from core.normalization_service import normalize_batch, normalize_sales_batch
from core.parsing_utils import dataframe_to_safe_csv_bytes, escape_like_prefix, sanitize_csv_cell
from core.reconciliation_service import (
    get_reconciliation_count,
    get_reconciliation_rows,
    reconcile_all,
)
from core.sales_analytics_service import get_sales_row_count
from importers.sap_unicode_parser import _encoding_from_prefix

PROFILE = {
    "interbranch_party_pattern": "",
    "interbranch_exclusions": [],
    "export_invoice_prefixes": ["EXP-"],
    "sample_customer_names": [],
    "scrap_code_prefix": "SCP",
    "marketing_code_prefix": "MKT",
}

SOURCE_FIELDS = [
    "Document Type", "Party Code", "Party Name", "Branch", "Invoice No", "Invoice Date",
    "Line Num", "Code", "Family", "HSNcode", "Serial/Batch No.", "Quantity", "UOM",
    "Amount", "CGSTAmt", "CGSTRate", "SGSTAmt", "SGSTRate", "IGSTAmt", "IGSTRate",
    "Total Amount", "Division", "AR Credit Memo No & dt", "PARTY ORDER NO", "SO No",
    "SO Date", "PI NO", "PI Date",
]
HEADERS_49 = SOURCE_FIELDS + [f"Extra {i}" for i in range(49 - len(SOURCE_FIELDS))]


def _sap_row(invoice_no, line_num, overrides=None):
    vals = {
        "Document Type": "A/R Invoice", "Party Code": "C-001", "Party Name": "Synthetic Buyer",
        "Branch": "Main", "Invoice No": invoice_no, "Invoice Date": "21-Dec-2026",
        "Line Num": str(line_num), "Code": "P-100", "Family": "Fam", "HSNcode": "90183990",
        "Serial/Batch No.": f"B-{line_num}", "Quantity": "1", "UOM": "Nos", "Amount": "100",
        "CGSTAmt": "0", "CGSTRate": "0", "SGSTAmt": "0", "SGSTRate": "0",
        "IGSTAmt": "18", "IGSTRate": "18", "Total Amount": "118", "Division": "Devices",
        "AR Credit Memo No & dt": "", "PARTY ORDER NO": "PO-1", "SO No": "SO-1",
        "SO Date": "20-Dec-2026", "PI NO": "PI-1", "PI Date": "19-Dec-2026",
    }
    if overrides:
        vals.update(overrides)
    return [vals.get(h, "") for h in HEADERS_49]


def _sap_bytes(rows):
    body = "\ufeff#" + "\t".join(HEADERS_49) + "\n"
    body += "\n".join("\t".join(r) for r in rows) + "\n"
    return body.encode("utf-16")


class V0312ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_dir, self.old_path = config.DATABASE_DIR, config.DATABASE_PATH
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = Path(self.temp.name) / "test.db"
        (config.DATABASE_DIR / "sap_sales_cleaner_profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        initialise_database()

    def tearDown(self):
        config.DATABASE_DIR, config.DATABASE_PATH = self.old_dir, self.old_path
        self.temp.cleanup()

    def _batch(self, source, rows, sha=None):
        with get_connection() as conn:
            bid = conn.execute(
                "INSERT INTO source_batches(source_type,file_name,file_sha256,row_count) VALUES(?,?,?,?)",
                (source, "synthetic.xlsx", sha or f"{source}-{id(rows)}", len(rows)),
            ).lastrowid
            for i, payload in enumerate(rows, 1):
                conn.execute(
                    "INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                    (bid, i, json.dumps(payload)),
                )
        return bid

    def test_reconcile_unmatched_bill_and_incremental_noop(self):
        sap = self._batch("SAP Export Sales", [
            {"Invoice No": "INV-1", "Currency": "USD", "Invoice Value": "100"},
            {"Invoice No": "INV-ONLY", "Currency": "USD", "Invoice Value": "200"},
        ])
        edis = self._batch("EDIS Shipping Bills", [
            {"Invoice No": "INV-1", "Shipping Bill No": "SB-1", "Fob Currency Code": "USD", "Export Bill Value": "100"},
            {"Invoice No": "INV-NONE", "Shipping Bill No": "SB-ONLY", "Fob Currency Code": "USD", "Export Bill Value": "50"},
        ])
        normalize_batch(sap)
        normalize_batch(edis)

        first = reconcile_all()
        self.assertEqual(first["matched"], 1)
        self.assertEqual(first["unmatched_invoice"], 1)
        self.assertEqual(first["unmatched_shipping_bill"], 1)
        self.assertEqual(first["write_stats"]["inserted"], 3)

        with get_connection() as conn:
            ids_before = {
                (r["invoice_id"], r["shipping_bill_id"]): r["reconciliation_id"]
                for r in conn.execute("SELECT reconciliation_id, invoice_id, shipping_bill_id FROM invoice_shipping_reconciliation")
            }

        second = reconcile_all()
        self.assertEqual(second["write_stats"]["inserted"], 0)
        self.assertEqual(second["write_stats"]["updated"], 0)
        self.assertEqual(second["write_stats"]["deleted"], 0)
        self.assertEqual(second["write_stats"]["unchanged"], 3)

        with get_connection() as conn:
            ids_after = {
                (r["invoice_id"], r["shipping_bill_id"]): r["reconciliation_id"]
                for r in conn.execute("SELECT reconciliation_id, invoice_id, shipping_bill_id FROM invoice_shipping_reconciliation")
            }
        self.assertEqual(ids_before, ids_after)

    def test_reviewed_rows_preserved_without_crash_or_duplicates(self):
        sap = self._batch("SAP Export Sales", [
            {"Invoice No": "INV-1", "Currency": "USD", "Invoice Value": "100"},
            {"Invoice No": "INV-UNM", "Currency": "USD", "Invoice Value": "200"},
            {"Invoice No": "INV-X", "Currency": "USD", "Invoice Value": "300"},
        ])
        edis = self._batch("EDIS Shipping Bills", [
            {"Invoice No": "INV-1", "Shipping Bill No": "SB-1", "Fob Currency Code": "USD", "Export Bill Value": "100"},
            {"Invoice No": "SB-NO-INV", "Shipping Bill No": "SB-UNM", "Fob Currency Code": "USD", "Export Bill Value": "50"},
            {"Invoice No": "OTHER-NO", "Shipping Bill No": "SB-X", "Fob Currency Code": "USD", "Export Bill Value": "300"},
        ])
        normalize_batch(sap)
        normalize_batch(edis)
        reconcile_all()

        with get_connection() as conn:
            conn.execute("UPDATE invoice_shipping_reconciliation SET reviewed=1, review_note='Approved'")
            # Manually link INV-X to SB-X despite differing invoice numbers
            inv_x = conn.execute("SELECT invoice_id FROM invoice_master WHERE invoice_no='INV-X'").fetchone()[0]
            sb_x = conn.execute("SELECT shipping_bill_id FROM shipping_bill_records WHERE shipping_bill_no='SB-X'").fetchone()[0]
            conn.execute("DELETE FROM invoice_shipping_reconciliation WHERE invoice_id=? AND shipping_bill_id IS NULL", (inv_x,))
            conn.execute("DELETE FROM invoice_shipping_reconciliation WHERE invoice_id IS NULL AND shipping_bill_id=?", (sb_x,))
            conn.execute(
                "INSERT INTO invoice_shipping_reconciliation(invoice_id,shipping_bill_id,status,match_method,reviewed,review_note) VALUES(?,?,?,?,1,'Manual link')",
                (inv_x, sb_x, "MATCHED", "MANUAL"),
            )

        reconcile_all()
        reconcile_all()
        with get_connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM invoice_shipping_reconciliation").fetchone()[0]
            inv_x_unmatched = conn.execute(
                "SELECT COUNT(*) FROM invoice_shipping_reconciliation WHERE invoice_id=? AND shipping_bill_id IS NULL", (inv_x,)
            ).fetchone()[0]
        self.assertEqual(total, 4)
        self.assertEqual(inv_x_unmatched, 0)

        # Voiding SAP batch hides unreviewed rows immediately and deletes on reconcile.
        sap2 = self._batch("SAP Export Sales", [{"Invoice No": "INV-VOID", "Currency": "USD", "Invoice Value": "10"}], sha="void-sha")
        normalize_batch(sap2)
        reconcile_all()
        with get_connection() as conn:
            conn.execute("UPDATE source_batches SET status='VOIDED' WHERE batch_id=?", (sap2,))
        self.assertEqual(get_reconciliation_count(), 4)
        self.assertEqual(len(get_reconciliation_rows(limit=100, offset=0)), 4)
        res = reconcile_all()
        self.assertEqual(res["write_stats"]["deleted"], 1)

    def test_chunked_import_matches_full_batch_cleaner_rules(self):
        # Row 1 (chunk 1): Export invoice for C-001; Row 3 (chunk 2): A/R Credit Memo for C-001 + dup of Row 1.
        raw = _sap_bytes([
            _sap_row("EXP-1", 1, {"Code": "P-1", "Serial/Batch No.": "L-1"}),
            _sap_row("DOM-2", 2, {"Party Code": "C-002", "Code": "P-2", "Serial/Batch No.": "L-2"}),
            _sap_row("CM-3", 3, {"Document Type": "A/R Credit Memo", "Code": "P-3", "Serial/Batch No.": "L-3"}),
            _sap_row("EXP-1", 4, {"Code": "P-1", "Serial/Batch No.": "L-1"}),
        ])
        res = _import_sap_file(
            "SAP Item-wise Sales", "chunked.xls", io.BytesIO(raw),
            hashlib.sha256(raw).hexdigest(), chunksize=2,
        )
        with get_connection() as conn:
            cm_type = conn.execute(
                "SELECT sale_type FROM cleaned_sales_fact_lines WHERE source_batch_id=? AND invoice_no='CM-3'",
                (res["batch_id"],),
            ).fetchone()[0]
            dups = conn.execute(
                "SELECT COUNT(*) FROM cleaned_sales_validation WHERE source_batch_id=? AND duplicate_invoice_item=1",
                (res["batch_id"],),
            ).fetchone()[0]
        self.assertEqual(cm_type, "Export")
        self.assertEqual(dups, 2)
        self.assertEqual(res["metadata"]["cleaner_duplicate_item_rows"], 2)

        # Manual full-batch rerun agrees identically.
        full = normalize_sales_batch(res["batch_id"], force=True)
        with get_connection() as conn:
            cm_type_full = conn.execute(
                "SELECT sale_type FROM cleaned_sales_fact_lines WHERE source_batch_id=? AND invoice_no='CM-3'",
                (res["batch_id"],),
            ).fetchone()[0]
            dups_full = conn.execute(
                "SELECT COUNT(*) FROM cleaned_sales_validation WHERE source_batch_id=? AND duplicate_invoice_item=1",
                (res["batch_id"],),
            ).fetchone()[0]
        self.assertEqual(cm_type_full, "Export")
        self.assertEqual(dups_full, 2)
        self.assertEqual(full["rows_normalized"], 4)

    def test_mixed_dates_and_nonfinite_numbers(self):
        base = {
            "Document Type": "A/R Invoice", "Party Code": "C-001", "Party Name": "Buyer",
            "Branch": "Main", "Invoice No": "EXP-1", "Invoice Date": "2026-12-21",
            "Code": "P-1", "Family": "Fam", "HSNcode": "9018", "Serial/Batch No.": "B-1",
            "Quantity": "1", "UOM": "Nos", "Amount": "100", "CGSTAmt": "0", "CGSTRate": "0",
            "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "18", "IGSTRate": "18",
            "Total Amount": "118", "Division": "Div", "AR Credit Memo No & dt": "",
            "PARTY ORDER NO": "PO1", "SO No": "SO1", "SO Date": "20-Dec-2026", "PI NO": "PI1", "PI Date": "19-Dec-2026",
        }
        cleaned, _ = clean_dataframe(pd.DataFrame([
            base,
            {**base, "Invoice No": "EXP-2", "Invoice Date": "22-12-2026"},
        ]), PROFILE)
        self.assertFalse(cleaned["Invoice Date"].isna().any())
        nums = to_number_series(pd.Series(["inf", "-inf", "NaN", "10.5"]))
        self.assertTrue(nums.iloc[:3].isna().all())
        self.assertEqual(nums.iloc[3], 10.5)

    def test_like_escape_csv_sanitize_and_binary_xls_reject(self):
        b = self._batch("SAP Item-wise Sales", [
            {
                "Document Type": "A/R Invoice", "Party Code": "C-1", "Party Name": "Buyer",
                "Branch": "Main", "Invoice No": "EXP-1", "Invoice Date": "2026-12-21",
                "Code": "P_1", "Family": "Fam", "HSNcode": "9018", "Serial/Batch No.": "B-1",
                "Quantity": "1", "UOM": "Nos", "Amount": "10", "CGSTAmt": "0", "CGSTRate": "0",
                "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "0", "IGSTRate": "0",
                "Total Amount": "10", "Division": "Div", "AR Credit Memo No & dt": "",
                "PARTY ORDER NO": "PO", "SO No": "SO", "SO Date": "2026-12-20", "PI NO": "PI", "PI Date": "2026-12-19",
            },
            {
                "Document Type": "A/R Invoice", "Party Code": "C-1", "Party Name": "Buyer",
                "Branch": "Main", "Invoice No": "EXP-2", "Invoice Date": "2026-12-21",
                "Code": "PX1", "Family": "Fam", "HSNcode": "9018", "Serial/Batch No.": "B-2",
                "Quantity": "1", "UOM": "Nos", "Amount": "10", "CGSTAmt": "0", "CGSTRate": "0",
                "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "0", "IGSTRate": "0",
                "Total Amount": "10", "Division": "Div", "AR Credit Memo No & dt": "",
                "PARTY ORDER NO": "PO", "SO No": "SO", "SO Date": "2026-12-20", "PI NO": "PI", "PI Date": "2026-12-19",
            },
        ])
        normalize_sales_batch(b)
        self.assertEqual(escape_like_prefix("P_1%\\"), "P\\_1\\%\\\\%")
        self.assertEqual(get_sales_row_count({"product_search": "P_"}), 1)
        self.assertEqual(sanitize_csv_cell("=1+1"), "'=1+1")
        self.assertEqual(sanitize_csv_cell("+10"), "'+10")
        self.assertEqual(sanitize_csv_cell("@SUM(A1)"), "'@SUM(A1)")
        csv_text = dataframe_to_safe_csv_bytes(pd.DataFrame({"a": ["=CMD()", "ok"]})).decode("utf-8-sig")
        self.assertIn("'=CMD()", csv_text)
        with self.assertRaisesRegex(ValueError, "binary Excel"):
            _encoding_from_prefix(bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 64)
        with self.assertRaisesRegex(ValueError, "ZIP/XLSX"):
            _encoding_from_prefix(b"PK\x03\x04" + b"\x00" * 64)

    def test_diagnostics_backup_wal_compact_and_repo_guard(self):
        b = self._batch("SAP Export Sales", [{"Invoice No": "INV-D", "Currency": "USD", "Invoice Value": "10"}])
        normalize_batch(b)
        diag = get_database_diagnostics()
        names = {t["table"] for t in diag["tables"]}
        self.assertIn("sales_fact_lines", names)
        self.assertIn("invoice_master", names)
        hist = record_diagnostics_snapshot(diag)
        self.assertTrue(hist.exists())
        self.assertTrue(run_integrity_and_fk_check()["ok"])
        wal = checkpoint_wal("PASSIVE")
        self.assertIn("checkpointed_frames", wal)
        backup = create_online_backup("test")
        self.assertTrue(backup.exists())
        with closing(sqlite3.connect(backup)) as bconn:
            self.assertEqual(bconn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        comp = compact_database()
        self.assertTrue(Path(comp["backup_path"]).exists())
        plans = measure_query_plans()
        self.assertTrue(all(p["error"] is None for p in plans))
        with self.assertRaisesRegex(ValueError, "outside the application/repository"):
            config.set_database_location(str(config.PROJECT_DIR / "inside_db"))

    def test_migration_007_from_v0311_schema_creates_backup(self):
        folder = Path(self.temp.name) / "v0311_upgrade"
        folder.mkdir()
        db_path = folder / "legacy.db"
        config.DATABASE_DIR = folder
        config.DATABASE_PATH = db_path
        with closing(sqlite3.connect(db_path)) as conn:
            conn.execute("CREATE TABLE source_batches(batch_id INTEGER PRIMARY KEY, source_type TEXT, file_name TEXT, file_sha256 TEXT, row_count INTEGER, status TEXT DEFAULT 'IMPORTED')")
            conn.execute("CREATE TABLE raw_source_rows(raw_row_id INTEGER PRIMARY KEY, batch_id INTEGER, source_row_number INTEGER, payload_json TEXT)")
            for fname in ("002_v020_normalized_reconciliation.sql", "003_v021_import_integrity.sql", "004_v030_sales_analytics.sql", "005_v031_cleaned_sales_analytics.sql", "006_v0311_remove_duplicate_cleaned_payload.sql"):
                conn.executescript((config.PROJECT_DIR / "migrations" / fname).read_text(encoding="utf-8"))
            conn.execute("INSERT INTO source_batches(batch_id,source_type,file_name,file_sha256,row_count) VALUES(1,'SAP Export Sales','s.xls','h1',1)")
            conn.execute("INSERT INTO raw_source_rows(raw_row_id,batch_id,source_row_number,payload_json) VALUES(1,1,1,'{\"Invoice No\":\"INV-1\"}')")
            conn.execute("INSERT INTO invoice_master(invoice_id,source_raw_row_id,source_batch_id,invoice_no,invoice_no_norm,source_payload_json) VALUES(1,1,1,'INV-1','INV1','{}')")
            conn.execute("INSERT INTO invoice_shipping_reconciliation(invoice_id,shipping_bill_id,status,match_method,reviewed) VALUES(1,NULL,'UNMATCHED_INVOICE','INVOICE_NUMBER',1)")
            conn.commit()
        initialise_database()
        backups = list(folder.glob("legacy_pre_v0312_*.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(db_path)) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(invoice_shipping_reconciliation)")}
            self.assertIn("record_fingerprint", cols)
            inv_notnull = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(invoice_shipping_reconciliation)")}["invoice_id"]
            self.assertEqual(inv_notnull, 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM invoice_shipping_reconciliation").fetchone()[0], 1)

    @unittest.skipUnless(importlib.util.find_spec("plotly"), "plotly not installed in this environment")
    def test_zero_value_chart_ticks(self):
        from ui.formatting import indian_plotly_chart
        fig = indian_plotly_chart(pd.DataFrame({"Month": ["2026-04"], "Value": [0]}), "Month", "Value", "bar")
        self.assertEqual(list(fig.layout.yaxis.ticktext), ["0"])


if __name__ == "__main__":
    unittest.main()
