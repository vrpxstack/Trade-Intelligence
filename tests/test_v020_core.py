from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import config
from core.database import initialise_database, get_connection
from core.normalization_service import normalize_amount, normalize_date, normalize_invoice_no, normalize_batch
from core.reconciliation_service import reconcile_all


class V020CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        folder = Path(self.temp.name)
        config.DATABASE_DIR = folder
        config.DATABASE_PATH = folder / "test.db"
        initialise_database()

    def tearDown(self):
        self.temp.cleanup()

    def _batch(self, source, rows):
        with get_connection() as conn:
            cur = conn.execute("INSERT INTO source_batches(source_type,file_name,file_sha256,row_count) VALUES(?,?,?,?)",
                               (source, "synthetic.xlsx", source + "-hash", len(rows)))
            batch_id = cur.lastrowid
            for i, payload in enumerate(rows, 1):
                conn.execute("INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                             (batch_id, i, json.dumps(payload)))
        return batch_id

    def test_normalizers(self):
        self.assertEqual(normalize_invoice_no(" inv 001 "), "INV001")
        self.assertEqual(normalize_date("11-Feb-2020"), "2020-02-11")
        self.assertEqual(normalize_amount("1,234.5"), "1234.50")
        self.assertIsNone(normalize_amount("not-a-number"))
        self.assertEqual(normalize_amount("1234.50-"), "-1234.50")
        self.assertIsNone(normalize_amount("NaN"))
        self.assertIsNone(normalize_amount("Infinity"))

    def test_idempotent_normalization_and_many_bills_per_invoice(self):
        sap = self._batch("SAP Export Sales", [{
            "Invoice No": "EXP-001", "Invoice Date": "21-Dec-2026", "Party Name": "Synthetic Buyer",
            "Domestic/Export": "Export", "Commercial/Sample": "Commercial", "Currency": "USD",
            "Taxable": "1000", "GST": "0", "Invoice Value": "1000", "Branch Name": "Vadodara"
        }])
        edis = self._batch("EDIS Shipping Bills", [
            {"Invoice No": "EXP-001", "Shipping Bill No": "SB100", "Shipping Bill Date": "22-Dec-2026", "Fob Currency Code": "USD", "Export Bill Value": "1000"},
            {"Invoice No": "EXP-001", "Shipping Bill No": "SB101", "Shipping Bill Date": "23-Dec-2026", "Fob Currency Code": "USD", "Export Bill Value": "1000"},
        ])
        first = normalize_batch(sap)
        second = normalize_batch(sap)
        normalize_batch(edis)
        self.assertEqual(first["rows_normalized"], 1)
        self.assertEqual(second["rows_normalized"], 0)
        result = reconcile_all()
        self.assertEqual(result["matched"], 2)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM invoice_master").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM shipping_bill_records").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM invoice_shipping_reconciliation WHERE status='MATCHED'").fetchone()[0], 2)

    def test_unmatched_invoice_and_currency_mismatch(self):
        sap = self._batch("SAP Export Sales", [
            {"Invoice No": "INV-A", "Currency": "USD", "Invoice Value": "500"},
            {"Invoice No": "INV-B", "Currency": "EUR", "Invoice Value": "250"},
        ])
        edis = self._batch("EDIS Shipping Bills", [
            {"Invoice No": "INV-A", "Shipping Bill No": "SB-A", "Fob Currency Code": "INR", "Export Bill Value": "500"}
        ])
        normalize_batch(sap)
        normalize_batch(edis)
        result = reconcile_all()
        self.assertEqual(result["currency_mismatch"], 1)
        self.assertEqual(result["unmatched_invoice"], 1)

    def test_duplicate_invoice_number_is_flagged_for_review(self):
        sap = self._batch("SAP Export Sales", [
            {"Invoice No": "DUP-1", "Invoice Date": "01-Dec-2026", "Currency": "USD", "Invoice Value": "100"},
            {"Invoice No": "DUP-1", "Invoice Date": "02-Dec-2026", "Currency": "USD", "Invoice Value": "100"},
        ])
        edis = self._batch("EDIS Shipping Bills", [
            {"Invoice No": "DUP-1", "Shipping Bill No": "SB-D1", "Fob Currency Code": "USD", "Export Bill Value": "100"}
        ])
        normalize_batch(sap)
        normalize_batch(edis)
        result = reconcile_all()
        self.assertEqual(result["multiple_possible_matches"], 2)

    def test_upgrade_creates_pre_migration_backup(self):
        folder = Path(self.temp.name) / "upgrade_case"
        folder.mkdir()
        db_path = folder / "test.db"
        legacy = sqlite3.connect(db_path)
        legacy.execute("CREATE TABLE legacy_marker(value TEXT)")
        legacy.execute("INSERT INTO legacy_marker VALUES ('preserve-me')")
        legacy.commit()
        legacy.close()
        config.DATABASE_DIR = folder
        config.DATABASE_PATH = db_path
        initialise_database()
        backups = list(folder.glob("test_pre_v0*.db"))
        self.assertGreaterEqual(len(backups), 1)
        with closing(sqlite3.connect(db_path)) as upgraded:
            self.assertEqual(upgraded.execute("SELECT value FROM legacy_marker").fetchone()[0], "preserve-me")
            self.assertGreaterEqual(upgraded.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0], 6)

    def test_raw_rows_preserved(self):
        batch = self._batch("SAP Export Sales", [{"Invoice No": "KEEP-1", "Currency": "USD"}])
        normalize_batch(batch)
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows WHERE batch_id=?", (batch,)).fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
