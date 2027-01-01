"""Tests for formula-safe Excel export and read-only SQL Query Explorer services."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

import config
from core.database import get_connection, initialise_database
from core.excel_export_service import (
    dataframe_to_excel_bytes,
    sanitize_filename,
    sanitize_sheet_name,
    sheets_to_excel_bytes,
)
from ui.export_panel import (
    RECON_COLUMNS,
    RECON_EXPORT_PRESETS,
    SALES_DETAIL_COLUMNS,
    SALES_EXPORT_PRESETS,
    TRANSIT_COLUMNS,
    TRANSIT_EXPORT_PRESETS,
    build_custom_workbook_bytes,
    select_dataframe_columns,
)
from core.normalization_service import normalize_sales_batch
from core.sql_explorer_service import (
    execute_readonly_query,
    get_starter_templates,
    list_database_objects,
    validate_readonly_sql,
)

SYNTH_SHARED_RULES = {
    "export_invoice_prefixes": ["EXP-"],
    "interbranch_company_prefixes": [],
    "sample_customer_names": [],
    "export_sample_suffix": "export",
    "scrap_item_prefixes": ["SCP"],
    "marketing_item_prefixes": ["MKT"],
}


class ExcelExportTests(unittest.TestCase):
    def test_sanitize_sheet_name_length_chars_and_uniqueness(self):
        used: set[str] = set()
        first = sanitize_sheet_name("Sales: A/B*C?[D] " + "x" * 30, used)
        second = sanitize_sheet_name("Sales: A/B*C?[D] " + "x" * 30, used)
        self.assertLessEqual(len(first), 31)
        self.assertLessEqual(len(second), 31)
        self.assertNotEqual(first.casefold(), second.casefold())
        for ch in ":\\/?*[]":
            self.assertNotIn(ch, first)

    def test_single_and_multi_sheet_excel_types_and_formula_safety(self):
        df = pd.DataFrame({
            "Invoice Date": ["2026-04-10", "2026-05-12"],
            "Customer": ["=CMD('calc')", "Safe Buyer"],
            "Amount": [12345.67, float("nan")],
            "Line Count": [2, 5],
        })
        blob = dataframe_to_excel_bytes(df, sheet_name="Sales Details")
        wb = load_workbook(io.BytesIO(blob), read_only=False, data_only=False)
        try:
            ws = wb["Sales Details"]
            self.assertEqual(ws.freeze_panes, "A2")
            self.assertEqual(ws["A2"].value.date(), date(2026, 4, 10))
            self.assertEqual(ws["A2"].number_format, "DD-MM-YYYY")
            self.assertEqual(ws["B2"].data_type, "s")
            self.assertEqual(ws["B2"].value, "=CMD('calc')")
            self.assertAlmostEqual(ws["C2"].value, 12345.67)
            self.assertEqual(ws["C2"].number_format, "#,##0.00;-#,##0.00")
            self.assertIsNone(ws["C3"].value)
            self.assertEqual(ws["D2"].number_format, "#,##0")
        finally:
            wb.close()

        multi = sheets_to_excel_bytes({
            "Overview": pd.DataFrame({"Category": ["Domestic"], "Total Amount": [100.0]}),
            "Empty Tab": pd.DataFrame(),
        })
        wb2 = load_workbook(io.BytesIO(multi), read_only=True)
        try:
            self.assertEqual(wb2.sheetnames, ["Overview", "Empty Tab"])
        finally:
            wb2.close()

    def test_sanitize_filename_and_custom_export_helpers(self):
        self.assertEqual(sanitize_filename(r"C:\temp\My Report: Q1?.xlsx"), "My_Report__Q1.xlsx")
        self.assertEqual(sanitize_filename("   "), "export.xlsx")
        self.assertTrue(sanitize_filename("a" * 120).endswith(".xlsx"))
        self.assertLessEqual(len(sanitize_filename("a" * 120)), 85)

        df = pd.DataFrame({"C": [3], "A": [1], "B": [2]})
        picked = select_dataframe_columns(df, ["B", "A", "MISSING"])
        self.assertEqual(list(picked.columns), ["B", "A"])

        blob, names = build_custom_workbook_bytes(
            {"Summary": pd.DataFrame({"Metric": ["X"], "Value": [1]}), "Details": df, "Ignored": df},
            selected_sheets=["Summary", "Details"],
            column_filter_sheets=["Details"],
            selected_columns=["B", "C"],
        )
        self.assertEqual(names, ["Summary", "Details"])
        wb = load_workbook(io.BytesIO(blob), read_only=True)
        try:
            self.assertEqual(wb.sheetnames, ["Summary", "Details"])
            self.assertEqual([c for c in next(wb["Details"].iter_rows(values_only=True))], ["B", "C"])
        finally:
            wb.close()

        with self.assertRaisesRegex(ValueError, "at least one sheet"):
            build_custom_workbook_bytes({"Summary": df}, selected_sheets=[])

    def test_export_presets_match_known_columns(self):
        for preset_name, cols in SALES_EXPORT_PRESETS.items():
            self.assertTrue(set(cols).issubset(SALES_DETAIL_COLUMNS), msg=preset_name)
        for preset_name, cols in TRANSIT_EXPORT_PRESETS.items():
            self.assertTrue(set(cols).issubset(TRANSIT_COLUMNS), msg=preset_name)
        for preset_name, cols in RECON_EXPORT_PRESETS.items():
            self.assertTrue(set(cols).issubset(RECON_COLUMNS), msg=preset_name)


class SqlExplorerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_dir, self.old_path = config.DATABASE_DIR, config.DATABASE_PATH
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = Path(self.temp.name) / "test.db"
        (config.DATABASE_DIR / "shared_cleaner_rules.json").write_text(json.dumps(SYNTH_SHARED_RULES), encoding="utf-8")
        initialise_database()
        payload = {
            "Document Type": "A/R Invoice", "Party Code": "C-1", "Party Name": "Alpha Clinic",
            "Branch": "Main", "Invoice No": "INV-1", "Invoice Date": "2026-04-10",
            "Code": "P-1", "Family": "Stents", "HSNcode": "9018", "Serial/Batch No.": "B-1",
            "Quantity": "2", "UOM": "Nos", "Amount": "100", "CGSTAmt": "0", "CGSTRate": "0",
            "SGSTAmt": "0", "SGSTRate": "0", "IGSTAmt": "18", "IGSTRate": "18",
            "Total Amount": "118", "Division": "Cardio", "AR Credit Memo No & dt": "",
            "PARTY ORDER NO": "PO-1", "SO No": "SO-1", "SO Date": "2026-04-09", "PI NO": "PI-1", "PI Date": "2026-04-08",
        }
        with get_connection() as conn:
            bid = conn.execute(
                "INSERT INTO source_batches(source_type,file_name,file_sha256,row_count) VALUES(?,?,?,?)",
                ("SAP Item-wise Sales", "s.xls", "sha-sql", 1),
            ).lastrowid
            conn.execute(
                "INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                (bid, 1, json.dumps(payload)),
            )
        normalize_sales_batch(bid)

    def tearDown(self):
        config.DATABASE_DIR, config.DATABASE_PATH = self.old_dir, self.old_path
        self.temp.cleanup()

    def test_validate_readonly_sql_guards(self):
        self.assertEqual(validate_readonly_sql("SELECT 1;"), "SELECT 1")
        # Keyword inside string literal or comment must be allowed.
        self.assertIn("DELETE", validate_readonly_sql("SELECT 'DELETE ME' AS note -- DROP table"))
        with self.assertRaisesRegex(ValueError, "single SQL statement"):
            validate_readonly_sql("SELECT 1; SELECT 2")
        for bad in (
            "DELETE FROM cleaned_sales_fact_lines",
            "DROP TABLE source_batches",
            "ATTACH DATABASE 'x.db' AS x",
            "WITH x AS (SELECT 1) UPDATE source_batches SET status='VOIDED'",
            "",
        ):
            with self.assertRaises(ValueError):
                validate_readonly_sql(bad)

    def test_execute_templates_schema_browser_and_truncation(self):
        objects = list_database_objects()
        names = {o["name"] for o in objects}
        self.assertIn("cleaned_sales_fact_lines", names)

        templates = get_starter_templates(shared_mode=False)
        for name, sql in templates.items():
            res = execute_readonly_query(sql, max_rows=50)
            self.assertIsInstance(res["df"], pd.DataFrame, msg=f"Template failed: {name}")

        trunc = execute_readonly_query(
            "SELECT 1 AS n UNION ALL SELECT 2 UNION ALL SELECT 3",
            max_rows=2,
        )
        self.assertTrue(trunc["truncated"])
        self.assertEqual(trunc["row_count"], 2)


if __name__ == "__main__":
    unittest.main()
