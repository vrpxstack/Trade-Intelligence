"""End-to-end integration tests between SAP-Daily-Sales-Automation (producer) and Trade-Intelligence (consumer)."""
from __future__ import annotations

import os
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

import config
from cleaner.sap_sales_cleaner import parse_invoice_dates
from core.database import (
    get_connection,
    get_db_file_signature,
    get_readonly_connection,
    initialise_database,
    is_shared_hana_db,
)
from core.db_maintenance_service import get_database_diagnostics, run_integrity_and_fk_check
from core.sales_analytics_service import (
    get_cleaner_validation_review_rows,
    get_hana_sync_status,
    get_sales_dashboard_bundle,
    get_sales_explorer_meta,
    get_sales_filter_options,
    get_sales_period_comparison,
    get_sales_row_count,
    get_sales_rows,
)
from core.transit_insurance_service import get_transit_meta, get_transit_monthly_sales_fast
from ui.components import clamp_page_number

SDSA_SRC = Path(
    os.environ.get("SDSA_SRC")
    or (Path(__file__).resolve().parents[3] / "SAP-Daily-Sales-Automation" / "src")
)


def _sap_row(doc_entry: int, inv_no: str, inv_date: str, party: str, code: str, amount: float, **overrides):
    gst = round(amount * 0.18, 2) if not inv_no.startswith("EXP-") else 0.0
    row = {
        "Document Type": "A/R Invoice",
        "Party Code": f"C-{doc_entry}",
        "Party Name": party,
        "Branch": "Mumbai",
        "Invoice No": inv_no,
        "Invoice Date": inv_date,
        "Line Num": 1,
        "Code": code,
        "Family": "Stents",
        "HSNcode": "9018",
        "Serial/Batch No.": f"B-{doc_entry}",
        "Quantity": 2,
        "UOM": "Nos",
        "Amount": amount,
        "CGSTAmt": 0,
        "CGSTRate": 0,
        "SGSTAmt": 0,
        "SGSTRate": 0,
        "IGSTAmt": gst,
        "IGSTRate": 18 if gst else 0,
        "Total Amount": round(amount + gst, 2),
        "Division": "Cardio",
        "AR Credit Memo No & dt": "",
        "PARTY ORDER NO": "PO-1",
        "SO No": "SO-1",
        "SO Date": inv_date,
        "PI NO": "PI-1",
        "PI Date": inv_date,
        "SAP ObjType": 13,
        "SAP DocEntry": doc_entry,
        "SAP LineNum": 0,
    }
    row.update(overrides)
    return row


class SharedDBUnitTests(unittest.TestCase):
    def test_iso_date_parsing_no_month_day_swap(self):
        series = pd.Series(["2026-04-10", "2026/04/10", "2026-05-12", "10-04-2026", "10-Apr-2026", "bad"])
        parsed = parse_invoice_dates(series).dt.strftime("%Y-%m-%d").tolist()
        self.assertEqual(parsed[:5], ["2026-04-10", "2026-04-10", "2026-05-12", "2026-04-10", "2026-04-10"])
        self.assertTrue(pd.isna(parse_invoice_dates(series).iloc[5]))

    def test_clamp_page_number(self):
        self.assertEqual(clamp_page_number(5, 2), 2)
        self.assertEqual(clamp_page_number(0, 3), 1)
        self.assertEqual(clamp_page_number(None, 3), 1)
        self.assertEqual(clamp_page_number(9, 0), 1)

    def test_set_database_location_accepts_exact_sqlite_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_dir, old_path, old_settings = config.DATABASE_DIR, config.DATABASE_PATH, config.SETTINGS_FILE
            try:
                config.SETTINGS_FILE = Path(tmp) / "settings.json"
                db_file = Path(tmp) / "shared" / "sap_daily_sales.sqlite3"
                saved = config.set_database_location(str(db_file))
                self.assertEqual(saved, db_file)
                self.assertEqual(config.DATABASE_DIR, db_file.parent)
                config.load_database_location()
                self.assertEqual(config.DATABASE_PATH, db_file)
                with self.assertRaisesRegex(ValueError, "outside the application/repository"):
                    config.set_database_location(str(config.PROJECT_DIR / "bad.sqlite3"))
            finally:
                config.DATABASE_DIR, config.DATABASE_PATH, config.SETTINGS_FILE = old_dir, old_path, old_settings


@unittest.skipUnless(SDSA_SRC.is_dir(), "Sibling SAP-Daily-Sales-Automation repo not present")
class CrossRepoSharedDBIntegrationTests(unittest.TestCase):
    def setUp(self):
        if str(SDSA_SRC) not in sys.path:
            sys.path.insert(0, str(SDSA_SRC))
        self.temp = tempfile.TemporaryDirectory()
        self.old_dir, self.old_path = config.DATABASE_DIR, config.DATABASE_PATH
        self.db_path = Path(self.temp.name) / "shared_trade.sqlite3"
        config.DATABASE_DIR = Path(self.temp.name)
        config.DATABASE_PATH = self.db_path

    def tearDown(self):
        config.DATABASE_DIR, config.DATABASE_PATH = self.old_dir, self.old_path
        self.temp.cleanup()

    def test_producer_to_consumer_end_to_end_and_cancellation(self):
        from reconciliation import reconcile_run
        from sqlite_store import SalesDatabase, clean_database_runs

        rules = {
            "export_invoice_prefixes": ["EXP-"],
            "interbranch_company_prefixes": ["Example Branch"],
            "sample_customer_names": ["sample clinic"],
            "export_sample_suffix": "export",
            "scrap_item_prefixes": ["SCP"],
            "marketing_item_prefixes": ["MKT"],
        }
        rows = [
            _sap_row(i, f"DOM-{i}", f"2026-04-{i:02d}", "Hospital A", "P-10", 1000.0)
            for i in range(1, 10)
        ] + [
            _sap_row(10, "EXP-10", "2026-04-10", "Global Med", "P-20", 2000.0, Branch="Delhi", Division="Ortho"),
            _sap_row(11, "DOM-11", "2026-05-12", "Sample Clinic", "P-30", 500.0, UOM="Box"),
            _sap_row(12, "DOM-12", "2026-05-15", "Hospital A", "MKT-01", 300.0),
        ]
        cols = list(rows[0].keys())

        # Producer (SAP-Daily-Sales-Automation) creates v3 shared DB, reconciles, and cleans.
        with SalesDatabase(self.db_path) as sdsa_db:
            r1 = sdsa_db.begin_run("Daily", date(2026, 4, 1), date(2026, 5, 31), cols)
            sdsa_db.insert_rows(r1, 1, cols, [tuple(r.values()) for r in rows])
            sdsa_db.finish_run(r1, "COMPLETED")
            reconcile_run(sdsa_db.connection, r1)
        clean_res = clean_database_runs(self.db_path, [r1], cleaner_rules=rules)
        self.assertEqual(clean_res["current_upserted"], 12)

        # Consumer (Trade-Intelligence) opens the exact same DB file.
        initialise_database()
        self.assertTrue(is_shared_hana_db())

        # Verify migration table isolation (no TEXT versions inside SDSA's INTEGER schema_migrations).
        with get_readonly_connection() as conn:
            sdsa_migs = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
            ti_migs = [r[0] for r in conn.execute("SELECT version FROM ti_schema_migrations ORDER BY version").fetchall()]
            self.assertEqual(sdsa_migs, [2, 3])
            self.assertIn("007_v0312_reconciliation_and_indexes", ti_migs)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM cleaned_sales_current")

        # Verify analytics read cleanly from v_sales_facts_active via read-only connections.
        meta = get_sales_explorer_meta()
        self.assertEqual(meta["mode"], "shared_hana")
        self.assertEqual(meta["total_lines"], 12)
        self.assertEqual(meta["min_date"], "2026-04-01")
        self.assertEqual(meta["max_date"], "2026-05-15")
        self.assertEqual(meta["cancelled_rows"], 0)

        opts = get_sales_filter_options()
        self.assertEqual(opts["division"], ["Cardio", "Ortho"])
        bundle = get_sales_dashboard_bundle({"value_basis": "Total Amount"})
        self.assertEqual(bundle["summary"]["invoice_count"], 12)
        # 10 rows × 1180 + EXP 2000 + Sample 590 + MKT 354 => verify exact April total
        april = [r for r in bundle["monthly"] if r["month"] == "2026-04"][0]
        self.assertAlmostEqual(april["sales_value"], 9 * 1180.0 + 2000.0)

        self.assertEqual(get_sales_row_count({"product_search": "P-2"}), 1)
        detail = get_sales_rows({"product_search": "P-2"})
        self.assertEqual(detail[0]["Invoice Date"], "2026-04-10")  # ISO date preserved cleanly

        comp = get_sales_period_comparison({"value_basis": "Amount"}, "2026-05", "MoM")
        self.assertEqual(comp["previous_period"], "2026-04")
        self.assertAlmostEqual(comp["sales_value"]["current"], 800.0)

        # Transit Insurance excludes Marketing (300) and includes Sample (500).
        ti_meta = get_transit_meta()
        self.assertEqual(ti_meta["count"], 12)
        ti = get_transit_monthly_sales_fast("2026-04-01", "2026-05-31")
        may_dom = [r for r in ti["domestic"] if r["month"] == "2026-05"]
        self.assertEqual(len(may_dom), 1)
        self.assertAlmostEqual(may_dom[0]["amount_ex_gst"], 500.0)

        sync = get_hana_sync_status()
        self.assertEqual(sync["active_lines"], 12)
        self.assertEqual(sync["fy_labels"], ["FY2026-27"])
        self.assertIsInstance(get_cleaner_validation_review_rows(), list)

        sig_before = get_db_file_signature()
        time.sleep(0.02)

        # Producer cancels DocEntry 12 (1 of 12 = 8.3% <= 10%).
        with SalesDatabase(self.db_path) as sdsa_db:
            r2 = sdsa_db.begin_run("Daily", date(2026, 4, 1), date(2026, 5, 31), cols)
            sdsa_db.insert_rows(r2, 1, cols, [tuple(r.values()) for r in rows[:11]])
            sdsa_db.finish_run(r2, "COMPLETED")
            reconcile_run(sdsa_db.connection, r2, max_unverified_cancellation_pct=10.0)

        sig_after = get_db_file_signature()
        self.assertNotEqual(sig_before, sig_after)

        meta_after = get_sales_explorer_meta()
        self.assertEqual(meta_after["total_lines"], 11)
        self.assertEqual(meta_after["cancelled_rows"], 1)

        diag = get_database_diagnostics()
        table_names = {t["table"] for t in diag["tables"]}
        self.assertIn("raw_payloads", table_names)
        self.assertIn("cleaned_sales_current", table_names)
        self.assertTrue(run_integrity_and_fk_check()["ok"])


if __name__ == "__main__":
    unittest.main()
