"""Load the private SAP Sales Cleaner classification profile from the DB folder."""
import json
from pathlib import Path
import config

PROFILE_FILENAME = "sap_sales_cleaner_profile.json"


def load_cleaner_profile():
    path = Path(config.DATABASE_DIR) / PROFILE_FILENAME
    if not path.exists():
        raise FileNotFoundError(
            f"Private SAP Sales Cleaner profile not found: {path}. "
            "Place the separately supplied sap_sales_cleaner_profile.json in your private database folder."
        )
    profile = json.loads(path.read_text(encoding="utf-8"))
    required = ("export_invoice_prefixes", "sample_customer_names", "scrap_code_prefix", "marketing_code_prefix")
    missing = [key for key in required if key not in profile]
    if missing:
        raise ValueError("SAP Sales Cleaner profile is missing settings: " + ", ".join(missing))
    return profile
