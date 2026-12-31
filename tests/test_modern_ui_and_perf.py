"""Tests for modernized UI components, formatting helpers, charts, and fast SQL queries."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

import config
from core.database import get_connection, initialise_database
from core.normalization_service import normalize_sales_batch
from core.sales_analytics_service import (
    _from_clause,
    get_monthly_sales,
    get_sales_breakdown,
    get_sales_dashboard_bundle,
    get_sales_explorer_meta,
    get_sales_quantity_by_uom,
    get_sales_summary,
)
from core.transit_insurance_service import (
    get_transit_meta,
    get_transit_monthly_sales,
    get_transit_monthly_sales_fast,
)
from ui.charts import _nice_ticks, _truncate
from ui.components import build_html_table, build_kpi_grid_html, build_page_header_html
from ui.formatting import format_dataframe_indian, format_indian_axis_tick

PROFILE = {
    "interbranch_party_pattern": "INTERNAL BRANCH",
    "interbranch_exclusions": [],
    "export_invoice_prefixes": ["EXP-"],
    "sample_customer_names": ["Sample Clinic"],
    "scrap_code_prefix": "SCP",
    "marketing_code_prefix": "MKT",
}


def _sales_payload(invoice_no, inv_date, party, code, amount, gst, total, **overrides):
    row = {
        "Document Type": "A/R Invoice",
        "Party Code": "C-1",
        "Party Name": party,
        "Branch": "Mumbai",
        "Invoice No": invoice_no,
        "Invoice Date": inv_date,
        "Line Num": "1",
        "Code": code,
        "Family": "Stents",
        "HSNcode": "9018",
        "Serial/Batch No.": f"B-{invoice_no}-{code}",
        "Quantity": "2",
        "UOM": "Nos",
        "Amount": str(amount),
        "CGSTAmt": "0",
        "CGSTRate": "0",
        "SGSTAmt": "0",
        "SGSTRate": "0",
        "IGSTAmt": str(gst),
        "IGSTRate": "18" if gst else "0",
        "Total Amount": str(total),
        "Division": "Cardio",
        "AR Credit Memo No & dt": "",
        "PARTY ORDER NO": "PO-1",
        "SO No": "SO-1",
        "SO Date": inv_date,
        "PI NO": "PI-1",
        "PI Date": inv_date,
    }
    row.update(overrides)
    return row


class ModernUIFormattingTests(unittest.TestCase):
    def test_axis_tick_compact_indian(self):
        self.assertEqual(format_indian_axis_tick(0), "0")
        self.assertEqual(format_indian_axis_tick(45000), "45,000")
        self.assertEqual(format_indian_axis_tick(250000), "2.5 L")
        self.assertEqual(format_indian_axis_tick(12000000), "1.2 Cr")
        self.assertEqual(format_indian_axis_tick(-10000000), "-1 Cr")
        self.assertEqual(format_indian_axis_tick(float("nan")), "")

    def test_format_dataframe_indian_preserves_source_and_formats(self):
        src = pd.DataFrame({
            "Name": ["A", "B"],
            "Amount": [1234567.5, None],
            "Rows": [12345, 0],
            "Flag": [True, False],
        })
        out = format_dataframe_indian(src)
        self.assertEqual(out.loc[0, "Amount"], "12,34,567.50")
        self.assertEqual(out.loc[1, "Amount"], "")
        self.assertEqual(out.loc[0, "Rows"], "12,345")
        self.assertEqual(out.loc[0, "Flag"], True)
        # Original numeric column remains unmutated for CSV exports.
        self.assertEqual(float(src.loc[0, "Amount"]), 1234567.5)

    def test_nice_ticks_and_truncate(self):
        ticks, labels, lo, hi = _nice_ticks([0, 35_000_000])
        self.assertEqual(lo, 0.0)
        self.assertGreaterEqual(hi, 35_000_000)
        self.assertTrue(any("Cr" in lbl for lbl in labels))
        self.assertEqual(_nice_ticks([0, 0])[1], ["0"])
        self.assertEqual(_truncate("Short", 10), "Short")
        self.assertTrue(_truncate("A very long product family description", 15).endswith("…"))

    def test_html_components_escape_untrusted_text(self):
        header = build_page_header_html("<script>alert(1)</script>", 'Sub "x"', badges=[("<b>Tag</b>", "navy")])
        self.assertNotIn("<script>", header)
        self.assertIn("&lt;script&gt;", header)
        self.assertNotIn("<b>Tag</b>", header)

        kpis = build_kpi_grid_html([
            {"label": "Sales <total>", "value": "1.23 Cr", "sub": "1,23,00,000.00", "delta": "+5.0%", "delta_dir": "up"}
        ])
        self.assertIn("&lt;total&gt;", kpis)
        self.assertIn("▲ +5.0%", kpis)

        df = pd.DataFrame({"Customer": ['<img src=x onerror=1>'], "Amount": [123456.78], "Count": [10]})
        table = build_html_table(
            df,
            numeric_cols=("Amount", "Count"),
            totals={"Customer": "Total", "Amount": "1,23,456.78", "Count": "10"},
            caption="Summary",
        )
        self.assertNotIn("<img", table)
        self.assertIn("&lt;img", table)
        self.assertIn('scope="col"', table)
        self.assertIn("1,23,456.78", table)
        self.assertIn("<tfoot>", table)
        self.assertIn('aria-label="Summary"', table)

        empty_html = build_html_table(pd.DataFrame(), empty_message="Nothing here")
        self.assertIn('role="status"', empty_html)
        self.assertIn("Nothing here", empty_html)


class FastQueryParityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_dir, self.old_path = config.DATABASE_DIR, config.DATABASE_PATH
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = Path(self.temp.name) / "test.db"
        (config.DATABASE_DIR / "sap_sales_cleaner_profile.json").write_text(json.dumps(PROFILE), encoding="utf-8")
        initialise_database()

        rows = [
            _sales_payload("DOM-1", "10-Apr-2026", "Hospital A", "P-10", 100000, 18000, 118000),
            _sales_payload("EXP-1", "15-Apr-2026", "Global Med", "P-20", 200000, 0, 200000, Branch="Delhi", Division="Ortho"),
            _sales_payload("IB-1", "05-May-2026", "INTERNAL BRANCH WEST", "P-10", 50000, 0, 50000, Division="Cardio"),
            _sales_payload("DOM-2", "12-May-2026", "Sample Clinic", "P-30", 1000, 180, 1180, UOM="Box", Family="Catheters"),
            _sales_payload("MKT-1", "18-May-2026", "Hospital A", "MKT-01", 500, 90, 590, Family="Promo"),
        ]
        with get_connection() as conn:
            bid = conn.execute(
                "INSERT INTO source_batches(source_type,file_name,file_sha256,row_count) VALUES(?,?,?,?)",
                ("SAP Item-wise Sales", "synth.xls", "sha-fast", len(rows)),
            ).lastrowid
            for i, payload in enumerate(rows, 1):
                conn.execute(
                    "INSERT INTO raw_source_rows(batch_id,source_row_number,payload_json) VALUES(?,?,?)",
                    (bid, i, json.dumps(payload)),
                )
        normalize_sales_batch(bid)

    def tearDown(self):
        config.DATABASE_DIR, config.DATABASE_PATH = self.old_dir, self.old_path
        self.temp.cleanup()

    def test_from_clause_skips_sector_join_when_unused(self):
        self.assertNotIn("sales_sector_mappings", _from_clause({}))
        self.assertIn("sales_sector_mappings", _from_clause({"sector": ["Cardiology"]}))
        self.assertIn("sales_sector_mappings", _from_clause({}, include_sector=True))

    def test_sales_bundle_and_meta_match_legacy_queries(self):
        meta = get_sales_explorer_meta()
        self.assertEqual(meta["total_lines"], 5)
        self.assertEqual(meta["pending_rows"], 0)
        self.assertEqual(meta["active_batches"], 1)
        self.assertEqual(meta["min_date"], "2026-04-10")
        self.assertEqual(meta["max_date"], "2026-05-18")

        filters = {"value_basis": "Total Amount"}
        bundle = get_sales_dashboard_bundle(filters)
        self.assertEqual(bundle["summary"], get_sales_summary(filters))
        self.assertEqual(
            [(r["month"], r["sales_value"]) for r in bundle["monthly"]],
            [(r["month"], r["sales_value"]) for r in get_monthly_sales(filters)],
        )
        self.assertEqual(bundle["divisions"], get_sales_breakdown("division", filters, 15))
        self.assertEqual(bundle["quantities"], get_sales_quantity_by_uom(filters))

    def test_transit_fast_matches_original_three_query_result(self):
        meta = get_transit_meta()
        self.assertEqual(meta["count"], 5)
        self.assertEqual(meta["division"], ["Cardio", "Ortho"])
        self.assertEqual(meta["branch"], ["Delhi", "Mumbai"])

        original = get_transit_monthly_sales("2026-04-01", "2026-05-31")
        fast = get_transit_monthly_sales_fast("2026-04-01", "2026-05-31")
        self.assertEqual(fast, original)
        # Marketing row excluded; Sample Clinic included in domestic.
        may_dom = [r for r in fast["domestic"] if r["month"] == "2026-05"]
        self.assertEqual(len(may_dom), 1)
        self.assertEqual(may_dom[0]["amount_ex_gst"], 1000.0)


@unittest.skipUnless(importlib.util.find_spec("plotly"), "plotly not installed in this environment")
class ModernPlotlyChartTests(unittest.TestCase):
    def test_all_modern_charts_construct_cleanly(self):
        from ui.charts import (
            horizontal_ranked_bar_chart,
            monthly_trend_chart,
            period_comparison_chart,
            status_breakdown_chart,
            storage_audit_chart,
            transit_monthly_chart,
        )

        monthly = pd.DataFrame({"Month": ["2026-04", "2026-05"], "Amount": [12_000_000, 18_000_000], "invoices": [10, 14]})
        self.assertEqual(len(monthly_trend_chart(monthly, "Month", "Amount", "invoices").data), 1)

        ranked = pd.DataFrame({"Division": ["Cardio", "Ortho"], "sales_value": [10_000_000, 5_000_000], "invoices": [8, 4]})
        self.assertEqual(len(horizontal_ranked_bar_chart(ranked, "Division", "sales_value", "invoices").data), 1)

        comp = period_comparison_chart("2026-05", 18_000_000, "2026-04", 12_000_000)
        self.assertEqual(len(comp.data), 1)

        ti_df = pd.DataFrame({"Month": ["2026-04"], "Calculated Sum Insured": [129800.0]})
        self.assertEqual(len(transit_monthly_chart({"domestic": ti_df, "export": pd.DataFrame(), "inter_branch": pd.DataFrame()}, "Calculated Sum Insured").data), 3)

        self.assertEqual(len(status_breakdown_chart({"MATCHED": 10, "UNMATCHED_INVOICE": 2}).data), 1)
        self.assertEqual(len(storage_audit_chart([{"table": "raw_source_rows", "dbstat_bytes": 1048576, "payload_bytes": 524288}]).data), 2)


if __name__ == "__main__":
    unittest.main()
