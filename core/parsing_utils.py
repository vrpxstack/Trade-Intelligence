"""Shared parsing, value-conversion, and safe-export helpers."""
from __future__ import annotations

from datetime import datetime
import pandas as pd

DATE_FORMATS = (
    "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y",
    "%d-%b-%Y", "%d %b %Y", "%d.%m.%Y", "%Y/%m/%d",
    "%d-%b-%y", "%d %b %y", "%d/%m/%y",
)

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def db_value(value):
    """Normalize a Python/pandas scalar for SQLite insertion."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return float(value)
    return str(value).strip() or None


def parse_iso_date(value) -> str | None:
    """Parse a supported date string into ISO YYYY-MM-DD, or None if invalid/blank."""
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def escape_like_prefix(value: str) -> str:
    """Escape SQLite LIKE wildcards so user input matches as a literal prefix."""
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


def sanitize_csv_cell(value):
    """Neutralize spreadsheet formula injection (CWE-1236) on untrusted strings."""
    if isinstance(value, str) and value and value[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


def dataframe_to_safe_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame as UTF-8-SIG CSV with formula-injection protection."""
    safe = df.copy()
    for col in safe.columns:
        series = safe[col]
        if pd.api.types.is_string_dtype(series) or series.dtype == object:
            safe[col] = series.map(sanitize_csv_cell)
    return safe.to_csv(index=False).encode("utf-8-sig")
