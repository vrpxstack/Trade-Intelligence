from __future__ import annotations
from io import BytesIO, StringIO
import csv
import pandas as pd

# Required anchors are deliberately strict: a workbook from another source must
# not be silently accepted merely because it is a valid Excel file.
REQUIRED_HEADERS = {
    "SAP Item-wise Sales": {"Invoice No", "Invoice Date", "Total Amount", "Line Num"},
    "SAP Export Sales": {"Invoice No", "Invoice Date", "Currency", "Invoice Value", "Party Name"},
    "EDIS Shipping Bills": {"Shipping Bill No", "Shipping Bill Date", "Invoice No", "Fob Currency Code", "Export Bill Value"},
    "IRM Report": {"Reference No", "Remittance Date", "Currency", "Amount"},
    "Utilization Report": {"TRRACS #", "Invoice No", "Realized Amount", "Realization Date", "Realized CurrencyCode"},
}


def _norm(v):
    return " ".join(str(v).strip().lower().replace("\ufeff", "").split()) if pd.notna(v) else ""


def _header_score(values, required):
    vals = {_norm(v) for v in values if _norm(v)}
    return len({_norm(v) for v in required} & vals)


def _detect_header_row(raw, required, scan_rows=30):
    best_idx, best_score = None, -1
    for idx in range(min(scan_rows, len(raw))):
        score = _header_score(raw.iloc[idx].tolist(), required)
        if score > best_score:
            best_idx, best_score = idx, score
    if best_idx is None or best_score < min(2, len(required)):
        raise ValueError("The workbook does not appear to belong to the selected source type. Check the selected source and required headers.")
    return best_idx


def _expand_pipe_column(raw):
    # Expand only when one cell per row contains a complete pipe-delimited record.
    candidates = []
    for col in raw.columns:
        vals = raw[col].fillna("").astype(str).tolist()
        nonempty = [v for v in vals if v.strip()]
        if nonempty and sum("|" in v for v in nonempty) / len(nonempty) >= 0.8:
            candidates.append(col)
    if not candidates:
        return raw, None
    candidate = candidates[0]
    side_cols = [c for c in raw.columns if c != candidate]
    for col in side_cols:
        if raw[col].fillna("").astype(str).str.strip().ne("").any():
            raise ValueError("Pipe-delimited records were found alongside populated worksheet columns. Import stopped to prevent field misalignment; remove the extra side columns or provide a clean export.")

    parsed_by_index = {}
    widths = []
    for idx, value in raw[candidate].items():
        value = "" if pd.isna(value) else str(value)
        if not value.strip():
            continue
        row = next(csv.reader(StringIO(value), delimiter="|", quoting=csv.QUOTE_NONE))
        parsed_by_index[idx] = row
        widths.append(len(row))
    if not parsed_by_index:
        raise ValueError("Pipe-delimited worksheet column did not contain records.")
    width = max(widths)
    expanded = pd.DataFrame(
        [parsed_by_index.get(idx, [""] * width) + [""] * (width - len(parsed_by_index.get(idx, []))) for idx in raw.index],
        index=raw.index,
    )
    return expanded, {
        "layout_detected": "pipe-delimited records inside an XLSX column",
        "delimiter": "|",
        "detected_columns": width,
        "rows_with_nonstandard_field_count": sum(n != width for n in widths),
        "nonstandard_widths": sorted({n for n in widths if n != width}),
    }


def parse_xlsx(file_bytes, source_type, sheet_name=0):
    try:
        raw = pd.read_excel(BytesIO(file_bytes), sheet_name=sheet_name, header=None, dtype=str, engine="openpyxl")
    except Exception as exc:
        raise ValueError(f"Could not read the Excel workbook: {exc}") from exc
    raw = raw.dropna(how="all")
    if raw.empty:
        raise ValueError("The workbook contains no non-empty rows.")
    raw, pipe_meta = _expand_pipe_column(raw)
    required = REQUIRED_HEADERS[source_type]
    detected = _detect_header_row(raw, required)
    header_values = raw.iloc[detected].tolist()
    headers, seen = [], {}
    for i, value in enumerate(header_values):
        name = str(value).strip() if pd.notna(value) else ""
        name = name or f"Column_{i+1}"
        seen[name] = seen.get(name, 0) + 1
        headers.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    missing = sorted(h for h in required if h not in headers)
    if missing:
        raise ValueError(f"This workbook does not match '{source_type}'. Missing required headers: {', '.join(missing)}")
    df = raw.iloc[detected + 1:].copy()
    df.columns = headers
    df = df.dropna(how="all").fillna("").reset_index(drop=True)
    meta = {"sheet": str(sheet_name), "header_row_1based": int(raw.index[detected] + 1), "required_headers_validated": sorted(required), "data_rows_retained": len(df)}
    if pipe_meta:
        meta.update(pipe_meta)
    return df, meta
