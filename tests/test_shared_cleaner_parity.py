"""Cross-repo parity tests proving Trade-Intelligence and SDSA produce identical cleaner output."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

import pandas as pd

import config
from cleaner.profile import SHARED_RULES_FILENAME, load_cleaner_profile
from cleaner.sap_sales_cleaner import (
    TARGET_COLUMNS,
    clean_dataframe as ti_clean_dataframe,
    cleaner_rules_hash as ti_rules_hash,
)

SDSA_SRC = Path(
    os.environ.get("SDSA_SRC")
    or (Path(__file__).resolve().parents[3] / "SAP-Daily-Sales-Automation" / "src")
)

SYNTH_SHARED_RULES = {
    "export_invoice_prefixes": ["EXP-", "EX2-"],
    "interbranch_company_prefixes": ["Acme Corp", "Beta Health"],
    "sample_customer_names": ["Sample   Clinic"],
    "export_sample_suffix": "export",
    "scrap_item_prefixes": ["SCP", "SCX"],
    "marketing_item_prefixes": ["MKT", "PRM"],
}


def _row(
    inv_no,
    inv_date,
    party_code,
    party_name,
    code,
    amount,
    *,
    doc_type="A/R Invoice",
    family="Stents",
    batch="B-1",
    cgst=0,
    cgst_rate=0,
    sgst=0,
    sgst_rate=0,
    igst=0,
    igst_rate=0,
    total=None,
    po="PO-1",
    so="SO-1",
    so_date="2026-04-01",
    pi="PI-1",
    pi_date="2026-04-01",
):
    tot = round(amount + cgst + sgst + igst, 2) if total is None else total
    return {
        "Document Type": doc_type,
        "Party Code": party_code,
        "Party Name": party_name,
        "Branch": "Main",
        "Invoice No": inv_no,
        "Invoice Date": inv_date,
        "Code": code,
        "Family": family,
        "HSNcode": "9018",
        "Serial/Batch No.": batch,
        "Quantity": "2",
        "UOM": "Nos",
        "Amount": str(amount),
        "CGSTAmt": str(cgst),
        "CGSTRate": str(cgst_rate),
        "SGSTAmt": str(sgst),
        "SGSTRate": str(sgst_rate),
        "IGSTAmt": str(igst),
        "IGSTRate": str(igst_rate),
        "Total Amount": str(tot),
        "Division": "Devices",
        "AR Credit Memo No & dt": "",
        "PARTY ORDER NO": po,
        "SO No": so,
        "SO Date": so_date,
        "PI NO": pi,
        "PI Date": pi_date,
    }


def _golden_dataset() -> pd.DataFrame:
    return pd.DataFrame([
        # 1. Commercial domestic
        _row("DOM-1", "2026-04-10", "C-1", "City Hospital", "P-100", 1000, igst=180, igst_rate=18),
        # 2. Export invoice (prefix EXP-)
        _row("EXP-1", "2026-05-12T00:00:00", "C-EX", "Global Buyer", "P-200", 2000),
        # 3. Export credit memo inheriting Export from C-EX
        _row("CM-1", "10-04-2026", "C-EX", "Global Buyer", "P-200", -200, doc_type="A/R Credit Memo"),
        # 4. Inter-branch Pvt Ltd with branch suffix
        _row("IB-1", "10-Apr-2026", "C-IB1", "Acme Corp Pvt. Ltd. - West", "P-100", 500),
        # 5. Inter-branch Private Limited
        _row("IB-2", "2026-04-02", "C-IB2", "Beta Health Private Limited", "P-100", 500),
        # 6. Export-sample entity -> Commercial Sale + Sample (excluded from Inter-Branch)
        _row("SMP-1", "2026-04-03", "C-S1", "Acme Corp Pvt Ltd - Export", "P-100", 100),
        # 7. Named sample customer (whitespace collapsed)
        _row("SMP-2", "2026-04-04", "C-S2", "sample clinic", "P-100", 100),
        # 8. Scrap item prefix (2nd prefix SCX)
        _row("SCR-1", "2026-04-05", "C-1", "City Hospital", "SCX-99", 50),
        # 9. Marketing item prefix (2nd prefix PRM)
        _row("MKT-1", "2026-04-06", "C-1", "City Hospital", "PRM-01", 75),
        # 10. Blank Code & Family with PO -> Bank Charges
        _row("BNK-1", "2026-04-07", "C-1", "City Hospital", "", 25, family="", po="PO-BANK"),
        # 11. Blank Code & Family with no doc refs -> Marketing
        _row("MKT-2", "2026-04-08", "C-1", "City Hospital", "", 30, family="", po="", so="", so_date="", pi="", pi_date=""),
        # 12. Duplicate key + GST zero-amount rate correction + total mismatch
        _row("DOM-1", "2026-04-10", "C-1", "City Hospital", "P-100", 1000, igst=0, igst_rate=18, total=1050),
    ])


class SharedProfileLoaderTests(unittest.TestCase):
    def test_prefers_shared_rules_and_validates_legacy_regex(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_dir = Path(tmp)
            # Missing both files -> actionable FileNotFoundError
            with self.assertRaisesRegex(FileNotFoundError, SHARED_RULES_FILENAME):
                load_cleaner_profile(db_dir)

            # Invalid regex in legacy profile fails fast with ValueError
            legacy_path = db_dir / "sap_sales_cleaner_profile.json"
            legacy_path.write_text(json.dumps({
                "export_invoice_prefixes": ["EXP-"],
                "sample_customer_names": [],
                "scrap_code_prefix": "SCP",
                "marketing_code_prefix": "MKT",
                "interbranch_party_pattern": "[unclosed",
            }), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with self.assertRaisesRegex(ValueError, "Invalid interbranch_party_pattern"):
                    load_cleaner_profile(db_dir)
                self.assertTrue(any(issubclass(w.category, DeprecationWarning) for w in caught))

            # Presence of shared_cleaner_rules.json takes priority cleanly (no warning)
            shared_path = db_dir / SHARED_RULES_FILENAME
            shared_path.write_text(json.dumps(SYNTH_SHARED_RULES), encoding="utf-8")
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                loaded = load_cleaner_profile(db_dir)
                self.assertEqual(loaded["scrap_item_prefixes"], ["SCP", "SCX"])
                self.assertFalse(any(issubclass(w.category, DeprecationWarning) for w in caught))

            # Malformed type in shared file raises ValueError
            shared_path.write_text(json.dumps({**SYNTH_SHARED_RULES, "scrap_item_prefixes": "SCP"}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "list of strings"):
                load_cleaner_profile(db_dir)


@unittest.skipUnless(SDSA_SRC.is_dir(), "Sibling SAP-Daily-Sales-Automation repo not present")
class CrossRepoCleanerParityTests(unittest.TestCase):
    def test_identical_classifications_and_rules_hash_across_both_repos(self):
        if str(SDSA_SRC) not in sys.path:
            sys.path.insert(0, str(SDSA_SRC))
        from cleaner_engine import clean_dataframe as sdsa_clean_dataframe, cleaner_rules_hash as sdsa_rules_hash
        spec = importlib.util.spec_from_file_location("sdsa_config", SDSA_SRC / "config.py")
        sdsa_config = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sdsa_config)
        sdsa_get_cleaner_rules = sdsa_config.get_cleaner_rules

        with tempfile.TemporaryDirectory() as tmp:
            db_dir = Path(tmp)
            db_path = db_dir / "shared.sqlite3"
            (db_dir / SHARED_RULES_FILENAME).write_text(json.dumps(SYNTH_SHARED_RULES), encoding="utf-8")

            # Both loaders read the exact same file next to the DB.
            sdsa_rules = sdsa_get_cleaner_rules({"cleaner": {"export_invoice_prefixes": ["WRONG-"]}}, db_path=db_path)
            ti_rules = load_cleaner_profile(db_dir)
            self.assertEqual(sdsa_rules, ti_rules)
            self.assertEqual(sdsa_rules_hash(sdsa_rules), ti_rules_hash(ti_rules))

            df = _golden_dataset()
            ti_out, ti_val = ti_clean_dataframe(df.copy(), ti_rules)
            sdsa_res = sdsa_clean_dataframe(df.copy(), rules=sdsa_rules)
            sdsa_out, sdsa_val = sdsa_res["cleaned_dataframe"], sdsa_res["validation_dataframe"]

            # Verify exact column-for-column parity on all 28 TARGET_COLUMNS.
            self.assertEqual(list(ti_out.columns), TARGET_COLUMNS)
            self.assertEqual(list(sdsa_out.columns), TARGET_COLUMNS)
            for col in TARGET_COLUMNS:
                if pd.api.types.is_datetime64_any_dtype(ti_out[col]):
                    self.assertEqual(
                        ti_out[col].dt.strftime("%Y-%m-%d").fillna("<NaT>").tolist(),
                        sdsa_out[col].dt.strftime("%Y-%m-%d").fillna("<NaT>").tolist(),
                        msg=f"Mismatch in date column {col}",
                    )
                elif pd.api.types.is_numeric_dtype(ti_out[col]):
                    pd.testing.assert_series_equal(ti_out[col].astype("float64"), sdsa_out[col].astype("float64"), check_names=False)
                else:
                    self.assertEqual(
                        ti_out[col].fillna("<NONE>").tolist(),
                        sdsa_out[col].fillna("<NONE>").tolist(),
                        msg=f"Mismatch in text column {col}",
                    )

            # Spot-check critical business classifications explicitly.
            self.assertEqual(ti_out.loc[2, "Sale Type"], "Export")            # CM-1 inherits Export
            self.assertEqual(ti_out.loc[3, "Sale Classification"], "Inter-Branch Sale")
            self.assertEqual(ti_out.loc[4, "Sale Classification"], "Inter-Branch Sale")
            self.assertEqual(ti_out.loc[5, "Sale Classification"], "Commercial Sale")
            self.assertEqual(ti_out.loc[5, "Sale Nature"], "Sample")
            self.assertEqual(ti_out.loc[6, "Sale Nature"], "Sample")
            self.assertEqual(ti_out.loc[7, "Sale Category"], "Scrap Sales")
            self.assertEqual(ti_out.loc[8, "Sale Category"], "Marketing")
            self.assertEqual(ti_out.loc[9, "Sale Category"], "Bank Charges")
            self.assertEqual(ti_out.loc[10, "Sale Category"], "Marketing")
            self.assertEqual(ti_out.loc[0, "Invoice Date"].strftime("%Y-%m-%d"), "2026-04-10")
            self.assertEqual(ti_out.loc[1, "Invoice Date"].strftime("%Y-%m-%d"), "2026-05-12")

            # Verify validation parity.
            for vcol in (
                "CGST Validation",
                "SGST Validation",
                "IGST Validation",
                "Validation Status",
                "Duplicate Invoice/Item",
            ):
                self.assertEqual(ti_val[vcol].tolist(), sdsa_val[vcol].tolist(), msg=f"Validation mismatch in {vcol}")
            pd.testing.assert_series_equal(
                ti_val["Reconciliation Difference"].astype("float64"),
                sdsa_val["Reconciliation Difference"].astype("float64"),
                check_names=False,
            )


if __name__ == "__main__":
    unittest.main()
