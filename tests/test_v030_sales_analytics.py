import json
import tempfile
import unittest
from pathlib import Path

import config
from core.database import initialise_database, get_connection
from core.sales_analytics_service import (
    normalize_sales_batch, get_sales_summary, get_sales_rows, save_sector_mapping,
    get_sales_filter_options, get_monthly_sales, get_sales_breakdown,
)

BASE = {
    "Document Type": "A/R Invoice", "Party Code": "C-001", "Party Name": "Buyer A",
    "Branch": "Vadodara", "Invoice No": "EXP-1", "Invoice Date": "21-Dec-2026",
    "Code": "P-100", "Family": "Catheter", "HSNcode": "90183990", "Serial/Batch No.": "B-01",
    "Quantity": "2", "UOM": "Nos", "Amount": "1000", "CGSTAmt": "0", "CGSTRate": "0",
    "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "180", "IGSTRate": "18",
    "Total Amount": "1180", "Division": "Devices", "AR Credit Memo No & dt": "",
    "Party Order No": "PO-1", "SO No": "SO-1", "SO Date": "20-Dec-2026", "PI No": "PI-1", "PI Date": "19-Dec-2026",
}

class V030SalesAnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = config.DATABASE_DIR / "test.db"
        initialise_database()
        profile = {
            "interbranch_party_pattern": r"^InterBranch Company(?:\s*-\s*.+)?$",
            "interbranch_exclusions": ["InterBranch Company - Export"],
            "export_invoice_prefixes": ["EXP-"],
            "sample_customer_names": ["Sample Customer"],
            "scrap_code_prefix": "SCP",
            "marketing_code_prefix": "MKT",
        }
        (config.DATABASE_DIR / "sap_sales_cleaner_profile.json").write_text(json.dumps(profile), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def _batch(self, rows):
        with get_connection() as conn:
            cur = conn.execute("INSERT INTO source_batches(source_type,file_name,file_sha256,row_count) VALUES(?,?,?,?)",
                               ("SAP Item-wise Sales", "synthetic.xls", "synthetic-hash-" + str(len(rows)), len(rows)))
            batch = cur.lastrowid
            for i, row in enumerate(rows, 1):
                conn.execute("INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                             (batch, i, json.dumps(row)))
        return batch

    def test_cleaner_normalization_is_idempotent(self):
        rows = [dict(BASE), {**BASE, "Invoice No": "EXP-1", "Code": "P-200", "Family": "Guidewire", "Amount": "500", "Total Amount": "590"}]
        batch = self._batch(rows)
        first = normalize_sales_batch(batch)
        second = normalize_sales_batch(batch)
        self.assertEqual(first["rows_normalized"], 2)
        self.assertTrue(second["already_current"])
        summary = get_sales_summary({})
        self.assertEqual(summary["line_count"], 2)
        self.assertEqual(summary["invoice_count"], 1)
        self.assertEqual(summary["sales_amount"], 1500)
        self.assertEqual(len(get_sales_rows({})), 2)

    def test_value_basis_changes_dashboard_aggregates(self):
        batch = self._batch([{**BASE, "Invoice No": "INV-VAL", "Code": "P-VAL", "Amount": "100", "Total Amount": "118"}])
        normalize_sales_batch(batch)
        before_tax = get_monthly_sales({"value_basis": "Amount"})
        including_tax = get_monthly_sales({"value_basis": "Total Amount"})
        self.assertEqual(before_tax[0]["sales_value"], 100)
        self.assertEqual(including_tax[0]["sales_value"], 118)
        breakdown = get_sales_breakdown("division", {"value_basis": "Total Amount"})
        self.assertEqual(breakdown[0]["sales_value"], 118)

    def test_sector_mapping_can_filter_customer_sales(self):
        batch = self._batch([{**BASE, "Invoice No": "INV-2", "Party Name": "Buyer B", "Amount": "250", "Total Amount": "250", "Division": "Surgery"}])
        normalize_sales_batch(batch)
        save_sector_mapping("CUSTOMER", "Buyer B", "Buyer B", "Cardiology")
        opts = get_sales_filter_options()
        self.assertIn("Cardiology", opts["sector"])
        filtered = get_sales_summary({"sector": ["Cardiology"]})
        self.assertEqual(filtered["line_count"], 1)
        self.assertEqual(filtered["sales_amount"], 250)

    def test_voided_batch_excluded_from_analytics(self):
        batch = self._batch([{**BASE, "Invoice No": "INV-3", "Code": "P-300", "Amount": "90", "Total Amount": "90"}])
        normalize_sales_batch(batch)
        with get_connection() as conn:
            conn.execute("UPDATE source_batches SET status='VOIDED' WHERE batch_id=?", (batch,))
        self.assertEqual(get_sales_summary({})["line_count"], 0)

if __name__ == "__main__":
    unittest.main()
