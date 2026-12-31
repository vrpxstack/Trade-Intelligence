import json
import tempfile
import unittest
from pathlib import Path

import config
from core.database import initialise_database, get_connection
from core.normalization_service import normalize_sales_batch
from core.sales_analytics_service import get_sales_summary, get_sales_filter_options


BASE = {
    "Document Type": "A/R Invoice", "Party Code": "C-001", "Party Name": "Buyer One",
    "Branch": "Vadodara", "Invoice No": "EXP-1001", "Invoice Date": "21-Dec-2026",
    "Code": "P-100", "Family": "Catheter", "HSNcode": "90183990", "Serial/Batch No.": "B-01",
    "Quantity": "2", "UOM": "Nos", "Amount": "1000", "CGSTAmt": "0", "CGSTRate": "5",
    "SGSTAmt": "0", "SGSTRate": "5", "IGSTAmt": "180", "IGSTRate": "18",
    "Total Amount": "1180", "Division": "Devices", "AR Credit Memo No & dt": "",
    "Party Order No": "PO-1", "SO No": "SO-1", "SO Date": "20-Dec-2026", "PI No": "PI-1", "PI Date": "19-Dec-2026",
}


class V031CleanerPipelineTests(unittest.TestCase):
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
                               ("SAP Item-wise Sales", "sales.xls", "hash-" + str(len(rows)), len(rows)))
            batch_id = cur.lastrowid
            for i, row in enumerate(rows, 1):
                conn.execute("INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                             (batch_id, i, json.dumps(row)))
        return batch_id

    def test_cleaner_classifications_and_gst_correction_are_applied(self):
        rows = [
            dict(BASE),
            {**BASE, "Invoice No": "DOM-1002", "Code": "SCP-1", "Party Name": "Buyer Two"},
            {**BASE, "Invoice No": "DOM-1003", "Code": "MKT-1", "Party Name": "Buyer Three"},
            {**BASE, "Invoice No": "DOM-1004", "Code": "", "Family": "", "Party Order No": "PO-BANK", "SO No": "", "SO Date": "", "PI No": "", "PI Date": ""},
            {**BASE, "Invoice No": "DOM-1005", "Code": "", "Family": "", "Party Order No": "", "SO No": "", "SO Date": "", "PI No": "", "PI Date": ""},
        ]
        batch_id = self._batch(rows)
        result = normalize_sales_batch(batch_id)
        self.assertEqual(result["rows_normalized"], 5)
        with get_connection() as conn:
            facts = conn.execute("SELECT invoice_no,sale_type,sale_nature,sale_category,cgst_rate,sgst_rate FROM cleaned_sales_fact_lines ORDER BY sales_line_id").fetchall()
            validations = conn.execute("SELECT COUNT(*) FROM cleaned_sales_validation").fetchone()[0]
        self.assertEqual(facts[0]["sale_type"], "Export")
        self.assertEqual(facts[1]["sale_category"], "Scrap Sales")
        self.assertEqual(facts[2]["sale_category"], "Marketing")
        self.assertEqual(facts[3]["sale_category"], "Bank Charges")
        self.assertEqual(facts[4]["sale_category"], "Marketing")
        self.assertEqual(facts[0]["cgst_rate"], 0)
        self.assertEqual(facts[0]["sgst_rate"], 0)
        self.assertEqual(validations, 5)

    def test_raw_data_preserved_and_normalization_is_idempotent(self):
        batch_id = self._batch([dict(BASE)])
        first = normalize_sales_batch(batch_id)
        second = normalize_sales_batch(batch_id)
        with get_connection() as conn:
            raw_count = conn.execute("SELECT COUNT(*) FROM raw_source_rows WHERE batch_id=?", (batch_id,)).fetchone()[0]
            clean_count = conn.execute("SELECT COUNT(*) FROM cleaned_sales_fact_lines WHERE source_batch_id=?", (batch_id,)).fetchone()[0]
        self.assertFalse(first["already_current"])
        self.assertTrue(second["already_current"])
        self.assertEqual(raw_count, 1)
        self.assertEqual(clean_count, 1)
        self.assertEqual(get_sales_summary({})["line_count"], 1)


    def test_cleaned_facts_reference_raw_payload_without_duplicate_json(self):
        batch_id = self._batch([dict(BASE)])
        normalize_sales_batch(batch_id)
        with get_connection() as conn:
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(cleaned_sales_fact_lines)")}
            fact = conn.execute(
                "SELECT source_raw_row_id, invoice_no FROM cleaned_sales_fact_lines WHERE source_batch_id=?",
                (batch_id,),
            ).fetchone()
            raw = conn.execute(
                "SELECT payload_json FROM raw_source_rows WHERE raw_row_id=?", (fact["source_raw_row_id"],)
            ).fetchone()
        self.assertNotIn("source_payload_json", columns)
        self.assertEqual(json.loads(raw["payload_json"])["Invoice No"], fact["invoice_no"])

    def test_duplicate_lines_are_flagged_not_deleted(self):
        duplicate = {**BASE, "Invoice No": "TI-DUP-1", "Code": "P-DUP", "Serial/Batch No.": "LOT-1"}
        batch_id = self._batch([duplicate, dict(duplicate)])
        result = normalize_sales_batch(batch_id)
        with get_connection() as conn:
            facts = conn.execute("SELECT COUNT(*) FROM cleaned_sales_fact_lines WHERE source_batch_id=?", (batch_id,)).fetchone()[0]
            flagged = conn.execute("SELECT COUNT(*) FROM cleaned_sales_validation WHERE source_batch_id=? AND duplicate_invoice_item=1", (batch_id,)).fetchone()[0]
        self.assertEqual(facts, 2)
        self.assertEqual(flagged, 2)
        self.assertEqual(result["rows_normalized"], 2)

    def test_interbranch_and_sample_classifications(self):
        rows = [
            {**BASE, "Invoice No": "DOM-1", "Party Name": "InterBranch Company - Surat"},
            {**BASE, "Invoice No": "DOM-2", "Party Name": "Sample Customer"},
            {**BASE, "Invoice No": "DOM-3", "Party Name": "InterBranch Company Pte Limited"},
        ]
        batch_id = self._batch(rows)
        normalize_sales_batch(batch_id)
        with get_connection() as conn:
            rows = conn.execute("SELECT sale_classification,sale_nature FROM cleaned_sales_fact_lines ORDER BY sales_line_id").fetchall()
        self.assertEqual(rows[0]["sale_classification"], "Inter-Branch Sale")
        self.assertEqual(rows[1]["sale_nature"], "Sample")
        self.assertEqual(rows[2]["sale_classification"], "Commercial Sale")

    def test_filter_options_are_reduced_to_useful_dimensions(self):
        batch_id = self._batch([dict(BASE)])
        normalize_sales_batch(batch_id)
        options = get_sales_filter_options()
        self.assertIn("division", options)
        self.assertIn("sale_category", options)
        self.assertNotIn("serial_batch_no", options)
        self.assertNotIn("uom", options)


if __name__ == "__main__":
    unittest.main()
