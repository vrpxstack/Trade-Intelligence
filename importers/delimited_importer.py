from __future__ import annotations

from io import StringIO
import csv
from collections import Counter
try:
    import chardet
except ImportError:  # Static UTF-8/cp1252/latin1 fallbacks cover standard bank exports.
    chardet = None
import pandas as pd


def parse_delimited_file(file_bytes: bytes) -> tuple[pd.DataFrame, dict]:
    """Parse CSV/TXT exports with automatic delimiter detection, including pipe."""
    if file_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = file_bytes.decode("utf-16")
        encoding = "utf-16"
    else:
        detected = chardet.detect(file_bytes).get("encoding") if chardet else None
        candidates = [detected, "utf-8-sig", "utf-8", "cp1252", "latin1"]
        text, encoding = None, None
        for candidate in candidates:
            if not candidate:
                continue
            try:
                text = file_bytes.decode(candidate)
                encoding = candidate
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if text is None:
            text, encoding = file_bytes.decode("latin1", errors="replace"), "latin1-replace"

    sample = "\n".join(text.splitlines()[:50])
    candidates = [("|", "pipe"), ("\t", "tab"), (",", "comma"), (";", "semicolon")]
    scores = {}
    for delimiter, label in candidates:
        try:
            rows = list(csv.reader(StringIO(sample), delimiter=delimiter, quoting=csv.QUOTE_NONE))
            widths = [len(row) for row in rows if row]
            if widths:
                common_width, count = Counter(widths).most_common(1)[0]
                scores[delimiter] = (count, common_width, sum(widths))
            else:
                scores[delimiter] = (0, 0, 0)
        except csv.Error:
            scores[delimiter] = (0, 0, 0)

    delimiter = max(scores, key=scores.get)
    rows = list(csv.reader(StringIO(text), delimiter=delimiter, quoting=csv.QUOTE_NONE))
    rows = [row for row in rows if any(str(cell).strip() for cell in row)]
    if not rows:
        raise ValueError("The delimited file contains no non-empty rows.")

    # For bank CSV exports, the header is normally the first non-empty row.
    header_idx = 0
    headers = [str(v).strip().lstrip("\ufeff") or f"Column_{i+1}" for i,v in enumerate(rows[header_idx])]
    max_width = max(max(len(r) for r in rows), len(headers))
    headers.extend(f"Extra_Column_{i+1}" for i in range(len(headers), max_width))
    seen, clean = {}, []
    for i, name in enumerate(headers):
        seen[name] = seen.get(name, 0) + 1
        clean.append(name if seen[name] == 1 else f"{name}_{seen[name]}")

    data_rows = rows[header_idx+1:]
    short = sum(len(r) < len(headers) for r in data_rows)
    long = sum(len(r) > len(headers) for r in data_rows)
    normalized = [r + [""]*(max_width-len(r)) for r in data_rows]
    df = pd.DataFrame(normalized, columns=clean, dtype=str).fillna("").reset_index(drop=True)
    return df, {
        "format": "delimited text",
        "encoding": encoding,
        "delimiter": repr(delimiter),
        "header_row_1based": 1,
        "data_rows_retained": len(df),
        "rows_shorter_than_header": short,
        "rows_longer_than_header": long,
    }
