"""Load shared_cleaner_rules.json (preferred) or legacy sap_sales_cleaner_profile.json from the DB folder."""
from __future__ import annotations

import json
import re
import warnings
from pathlib import Path

import config

SHARED_RULES_FILENAME = "shared_cleaner_rules.json"
PROFILE_FILENAME = "sap_sales_cleaner_profile.json"

_SHARED_LIST_KEYS = (
    "export_invoice_prefixes",
    "interbranch_company_prefixes",
    "sample_customer_names",
    "scrap_item_prefixes",
    "marketing_item_prefixes",
)
_SHARED_REQUIRED_KEYS = (
    "export_invoice_prefixes",
    "sample_customer_names",
    "scrap_item_prefixes",
    "marketing_item_prefixes",
)
_LEGACY_REQUIRED_KEYS = (
    "export_invoice_prefixes",
    "sample_customer_names",
    "scrap_code_prefix",
    "marketing_code_prefix",
)


def _validate_shared_rules(data: object, source_path: Path) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"Shared cleaner rules in {source_path} must be a JSON object.")
    missing = [key for key in _SHARED_REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError(f"Shared cleaner rules ({source_path}) missing settings: " + ", ".join(missing))
    for key in _SHARED_LIST_KEYS:
        if key in data and data[key] is not None:
            val = data[key]
            if not isinstance(val, (list, tuple)) or any(not isinstance(item, str) for item in val):
                raise ValueError(f"Shared cleaner rule '{key}' in {source_path} must be a list of strings.")
    if "export_sample_suffix" in data and data["export_sample_suffix"] is not None:
        if not isinstance(data["export_sample_suffix"], str):
            raise ValueError(f"Shared cleaner rule 'export_sample_suffix' in {source_path} must be a string.")
    return data


def _validate_legacy_profile(data: object, source_path: Path) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"SAP Sales Cleaner profile in {source_path} must be a JSON object.")
    missing = [key for key in _LEGACY_REQUIRED_KEYS if key not in data]
    if missing:
        raise ValueError("SAP Sales Cleaner profile is missing settings: " + ", ".join(missing))
    pattern = data.get("interbranch_party_pattern", "")
    if pattern:
        if not isinstance(pattern, str):
            raise ValueError("interbranch_party_pattern must be a string regex.")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"Invalid interbranch_party_pattern regex in {source_path}: {exc}") from exc
    return data


def load_cleaner_profile(db_dir: Path | str | None = None) -> dict:
    """Prefer shared_cleaner_rules.json alongside the DB; fall back to legacy profile with validation."""
    target_dir = Path(db_dir if db_dir is not None else config.DATABASE_DIR)
    shared_path = target_dir / SHARED_RULES_FILENAME
    if shared_path.exists():
        try:
            data = json.loads(shared_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {shared_path}: {exc}") from exc
        return _validate_shared_rules(data, shared_path)

    legacy_path = target_dir / PROFILE_FILENAME
    if legacy_path.exists():
        warnings.warn(
            f"Using legacy {PROFILE_FILENAME}; migrate to {SHARED_RULES_FILENAME} to keep "
            "Trade Intelligence and SAP-Daily-Sales-Automation in sync.",
            DeprecationWarning,
            stacklevel=2,
        )
        try:
            data = json.loads(legacy_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {legacy_path}: {exc}") from exc
        return _validate_legacy_profile(data, legacy_path)

    raise FileNotFoundError(
        f"Cleaner rules file not found in {target_dir}. "
        f"Place {SHARED_RULES_FILENAME} (recommended, shared with SAP-Daily-Sales-Automation) "
        f"or legacy {PROFILE_FILENAME} in your private database folder."
    )
