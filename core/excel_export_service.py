"""Formula-safe Excel (.xlsx) export helpers using openpyxl write-only streaming."""
from __future__ import annotations

import io
import math
import re
from datetime import date, datetime
from typing import Mapping

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

MAX_EXCEL_DATA_ROWS = 1_048_575
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_INVALID_SHEET_CHARS_RE = re.compile(r"[:\\/?*\[\]]")
_INVALID_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T\s].*)?$")


def sanitize_filename(name: str | None, default: str = "export") -> str:
    """Sanitize a user-supplied Excel filename safely for Windows and ensure .xlsx extension."""
    raw = str(name or "").strip()
    # Strip any pasted directory path components.
    raw = raw.replace("\\", "/").split("/")[-1]
    if raw.lower().endswith(".xlsx"):
        raw = raw[:-5]
    cleaned = _INVALID_FILENAME_CHARS_RE.sub("_", raw)
    cleaned = re.sub(r"\s+", "_", cleaned).strip(" ._")
    base = (cleaned[:80].rstrip(" ._")) or default
    return f"{base}.xlsx"

_FINANCIAL_TOKENS = (
    "amount",
    "value",
    "price",
    "gst",
    "sum insured",
    "calculated si",
    "reconciliation difference",
    "difference",
)
_COUNT_TOKENS = ("count", "rows", "lines", "invoices", "batch", "page", "duplicate")


def sanitize_sheet_name(name: str, used: set[str] | None = None) -> str:
    """Clamp and sanitize an Excel worksheet tab name to <=31 valid unique characters."""
    cleaned = _INVALID_SHEET_CHARS_RE.sub(" ", str(name or "Sheet")).strip() or "Sheet"
    cleaned = re.sub(r"\s+", " ", cleaned)
    base = cleaned[:31].rstrip() or "Sheet"
    if used is None:
        return base
    candidate = base
    idx = 2
    while candidate.casefold() in {u.casefold() for u in used}:
        suffix = f" ({idx})"
        candidate = base[: 31 - len(suffix)].rstrip() + suffix
        idx += 1
    used.add(candidate)
    return candidate


def _is_date_col(col_name: str) -> bool:
    low = str(col_name).lower()
    return "date" in low


def _is_financial_col(col_name: str) -> bool:
    low = str(col_name).lower()
    return any(tok in low for tok in _FINANCIAL_TOKENS)


def _is_count_col(col_name: str) -> bool:
    low = str(col_name).lower()
    return any(tok in low for tok in _COUNT_TOKENS)


def _coerce_excel_cell_value(value, is_date: bool):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, datetime):
        return value.date() if is_date else value
    if isinstance(value, date):
        return value
    if is_date and isinstance(value, str):
        text = value.strip()
        if _ISO_DATE_RE.match(text):
            try:
                return date.fromisoformat(text[:10])
            except ValueError:
                return value
    return value


def _write_sheet(wb: Workbook, title: str, df: pd.DataFrame) -> None:
    if df is None:
        df = pd.DataFrame()
    if len(df) > MAX_EXCEL_DATA_ROWS:
        raise ValueError(
            f"Sheet '{title}' has {len(df):,} rows, exceeding Excel's {MAX_EXCEL_DATA_ROWS:,}-row limit. "
            "Apply narrower filters or lower the row limit."
        )

    ws = wb.create_sheet(title=title)
    ws.freeze_panes = "A2"

    columns = [str(c) for c in df.columns]
    if not columns:
        ws.append(["No columns"])
        return

    header_font = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
    header_fill = PatternFill(fill_type="solid", fgColor="1F4E78")
    header_align = Alignment(vertical="center", wrap_text=True)

    header_cells = []
    date_flags = []
    money_flags = []
    count_flags = []
    widths = []
    for col in columns:
        cell = WriteOnlyCell(ws, value=col)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        header_cells.append(cell)
        date_flags.append(_is_date_col(col))
        money_flags.append(_is_financial_col(col))
        count_flags.append(_is_count_col(col))
        widths.append(min(max(len(col) + 4, 12), 40))

    # Sample first 200 rows to compute tidy column widths before streaming rows (openpyxl requirement).
    sample = df.head(200)
    for col_idx, col_name in enumerate(df.columns):
        max_len = widths[col_idx]
        for val in sample[col_name].tolist():
            if val is not None:
                try:
                    if pd.isna(val):
                        continue
                except (TypeError, ValueError):
                    pass
                text_len = len(str(val))
                if text_len + 2 > max_len:
                    max_len = min(text_len + 2, 42)
        ws.column_dimensions[get_column_letter(col_idx + 1)].width = max_len

    ws.append(header_cells)
    for row in df.itertuples(index=False, name=None):
        cells = []
        for idx, raw_val in enumerate(row):
            val = _coerce_excel_cell_value(raw_val, date_flags[idx])
            cell = WriteOnlyCell(ws, value=val)
            if isinstance(val, str) and val and val[0] in _FORMULA_PREFIXES:
                # Prevent Excel formula injection (CWE-1236) without altering displayed text.
                cell.data_type = "s"
            elif date_flags[idx] and isinstance(val, date):
                cell.number_format = "DD-MM-YYYY"
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                if money_flags[idx]:
                    cell.number_format = "#,##0.00;-#,##0.00"
                elif count_flags[idx] and float(val).is_integer():
                    cell.number_format = "#,##0"
            cells.append(cell)
        ws.append(cells)

    if len(df) > 0:
        last_col = get_column_letter(len(columns))
        ws.auto_filter.ref = f"A1:{last_col}{len(df) + 1}"


def sheets_to_excel_bytes(sheets: Mapping[str, pd.DataFrame]) -> bytes:
    """Serialize one or more DataFrames into a formula-safe in-memory .xlsx workbook."""
    if not sheets:
        raise ValueError("Provide at least one sheet to export.")
    wb = Workbook(write_only=True)
    used_names: set[str] = set()
    for raw_name, df in sheets.items():
        safe_name = sanitize_sheet_name(raw_name, used_names)
        _write_sheet(wb, safe_name, df)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def dataframe_to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Data") -> bytes:
    """Serialize a single DataFrame into a formula-safe in-memory .xlsx workbook."""
    return sheets_to_excel_bytes({sheet_name: df})
