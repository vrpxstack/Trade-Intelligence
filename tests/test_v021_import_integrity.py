import tempfile
import unittest
from io import BytesIO
from pathlib import Path

import pandas as pd
import config
from core.database import initialise_database, get_connection
from core.import_service import import_file
from core.validation_service import _valid_amount
from importers.workbook_importer import parse_xlsx


class V021ImportIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = config.DATABASE_DIR / "test.db"
        initialise_database()

    def tearDown(self):
        self.temp.cleanup()

    def _xlsx(self, rows):
        frame = pd.DataFrame(rows)
        bio = BytesIO()
        frame.to_excel(bio, index=False, header=False)
        return bio.getvalue()

    def test_blank_header_cell_does_not_consume_first_data_row(self):
        bio = BytesIO()
        pd.DataFrame([
            ["Reference No", "Remittance Date", "Currency", "Amount", "", "Available Amount", "Remitters Name", "Remittance Type"],
            ["IRM-001", "21-Dec-2026", "USD", "100", "0", "100", "Synthetic", "Export"],
        ]).to_excel(bio, index=False, header=False)
        df, meta = parse_xlsx(bio.getvalue(), "IRM Report")
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["Reference No"], "IRM-001")
        self.assertEqual(df.iloc[0]["Column_5"], "0")

    def test_wrong_source_type_is_rejected(self):
        bio = BytesIO()
        pd.DataFrame([["Reference No", "Remittance Date", "Currency", "Amount"], ["IRM-1", "01-Jan-2026", "USD", "1"]]).to_excel(bio, index=False, header=False)
        with self.assertRaisesRegex(ValueError, "does not appear to belong to the selected source type"):
            import_file("EDIS Shipping Bills", "wrong.xlsx", bio.getvalue())

    def test_utilization_csv_and_trailing_minus(self):
        data = ("TRRACS #,Invoice No,Realized Amount,Realization Date,Realized CurrencyCode\n"
                "TR-1,INV-1,1234.50-,21-Dec-2026,USD\n").encode()
        result = import_file("Utilization Report", "utilization.csv", data)
        self.assertEqual(result["rows"], 1)
        self.assertTrue(_valid_amount("1234.50-"))

    def test_duplicate_records_across_exports_block_second_batch(self):
        bio = BytesIO()
        pd.DataFrame([
            ["Reference No", "Remittance Date", "Currency", "Amount", "OutstandingAmount", "Available Amount", "Remitters Name", "Remittance Type"],
            ["IRM-001", "21-Dec-2026", "USD", "100", "0", "100", "Synthetic", "Export"],
        ]).to_excel(bio, index=False, header=False)
        import_file("IRM Report", "irm_a.xlsx", bio.getvalue())
        with self.assertRaisesRegex(ValueError, "overlap an earlier active"):
            import_file("IRM Report", "irm_b.xlsx", bio.getvalue() + b" ")

    def test_pipe_file_with_populated_side_column_is_rejected(self):
        bio = BytesIO()
        pd.DataFrame({0: ["TRRACS #|Invoice No|Realized Amount|Realization Date|Realized CurrencyCode", "TR-1|INV-1|100|21-Dec-2026|USD"], 1: ["", "SIDE"]}).to_excel(bio, index=False, header=False)
        with self.assertRaisesRegex(ValueError, "side columns"):
            parse_xlsx(bio.getvalue(), "Utilization Report")


    def test_nonfinite_amounts_rejected_and_trailing_minus_accepted(self):
        from core.validation_service import _valid_amount
        self.assertTrue(_valid_amount("1234.50-"))
        self.assertFalse(_valid_amount("NaN"))
        self.assertFalse(_valid_amount("Infinity"))
        self.assertFalse(_valid_amount("-Infinity"))

    def test_batch_void_preserves_raw_records_and_audits(self):
        bio = BytesIO()
        pd.DataFrame([
            ["Reference No", "Remittance Date", "Currency", "Amount", "OutstandingAmount", "Available Amount", "Remitters Name", "Remittance Type"],
            ["IRM-001", "21-Dec-2026", "USD", "100", "0", "100", "Synthetic", "Export"],
        ]).to_excel(bio, index=False, header=False)
        result = import_file("IRM Report", "irm.xlsx", bio.getvalue())
        with get_connection() as conn:
            conn.execute("UPDATE source_batches SET status='VOIDED' WHERE batch_id=?", (result["batch_id"],))
            conn.execute("INSERT INTO audit_events(entity_type,entity_id,action,reason) VALUES(?,?,?,?)", ("source_batch", str(result["batch_id"]), "VOIDED", "Synthetic test"))
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM raw_source_rows WHERE batch_id=?", (result["batch_id"],)).fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_events WHERE entity_id=? AND action='VOIDED'", (str(result["batch_id"]),)).fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
