"""Streaming parser for SAP Unicode tab-delimited exports stored with an .xls extension.

The format is text (normally UTF-16 LE with BOM), not an OLE/Excel workbook.
Rows are parsed with csv.QUOTE_NONE so literal quotes in descriptions are retained.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Iterator

import pandas as pd


EXPECTED_SAP_COLUMNS = (49, 51)


def _encoding_from_prefix(prefix: bytes) -> str:
    if prefix.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        raise ValueError(
            "This file is a binary Excel (.xls) workbook, not a SAP Unicode tab-delimited export. "
            "Re-export the report from SAP as Unicode text."
        )
    if prefix.startswith(b"PK\x03\x04"):
        raise ValueError(
            "This file is a ZIP/XLSX archive, not a SAP Unicode tab-delimited export."
        )
    if prefix.startswith(b"\xff\xfe"):
        return "utf-16"
    if prefix.startswith(b"\xfe\xff"):
        return "utf-16"
    if prefix.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    # SAP Unicode exports in the supported workflow are UTF-16 LE.
    sample = prefix[:4096]
    if sample and sample.count(b"\x00") > max(2, len(sample) // 10):
        return "utf-16-le"
    return "utf-8-sig"


def _clean_headers(row: list[str]) -> list[str]:
    headers = [str(value).lstrip("\ufeff").strip() for value in row]
    if headers:
        # SAP's export may prefix the first heading with '#'. This is a file
        # marker, not part of the SAP field name.
        headers[0] = headers[0].lstrip("#").strip()
    seen: dict[str, int] = {}
    result = []
    for idx, header in enumerate(headers):
        name = header or f"Column_{idx + 1}"
        seen[name] = seen.get(name, 0) + 1
        result.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return result


def iter_sap_unicode_chunks(
    source,
    chunksize: int = 25_000,
    expected_columns: int | tuple[int, ...] | None = EXPECTED_SAP_COLUMNS,
) -> Iterator[tuple[pd.DataFrame, dict]]:
    """Yield (DataFrame, metadata) chunks without reading the file into memory.

    `source` may be a filesystem path or a seekable binary file object. Each chunk
    contains string values; short rows are padded, while long rows are retained
    but treated as structural errors by default.
    """
    if chunksize <= 0:
        raise ValueError("chunksize must be a positive integer.")

    close_stream = False
    if isinstance(source, (str, Path)):
        binary = open(source, "rb")
        close_stream = True
    else:
        binary = source
        try:
            binary.seek(0)
        except Exception:
            pass

    try:
        prefix = binary.read(4096)
        encoding = _encoding_from_prefix(prefix)
        try:
            binary.seek(0)
            text_stream = io.TextIOWrapper(binary, encoding=encoding, newline="")
        except Exception:
            binary = io.BytesIO(prefix + binary.read())
            text_stream = io.TextIOWrapper(binary, encoding=encoding, newline="")

        try:
            reader = csv.reader(text_stream, delimiter="\t", quoting=csv.QUOTE_NONE, strict=False)
            header = None
            header_line = None
            buffer = []
            total_rows = 0
            short_rows = 0
            long_rows = 0
            for line_number, row in enumerate(reader, start=1):
                if not row or not any(str(cell).strip() for cell in row):
                    continue
                if header is None:
                    # SAP export header normally starts at the first non-empty row.
                    header = _clean_headers(row)
                    header_line = line_number
                    if expected_columns is not None:
                        allowed = (expected_columns,) if isinstance(expected_columns, int) else tuple(expected_columns)
                        if len(header) not in allowed:
                            expected_text = " or ".join(str(value) for value in allowed)
                            raise ValueError(
                                f"SAP header has {len(header)} columns; expected {expected_text}. "
                                "The import was stopped before writing any records."
                            )
                    continue

                if len(row) < len(header):
                    short_rows += 1
                    row = row + [""] * (len(header) - len(row))
                elif len(row) > len(header):
                    long_rows += 1
                    raise ValueError(
                        f"SAP data row {line_number} contains {len(row)} fields; "
                        f"the header contains {len(header)}. Import stopped to prevent field shifting."
                    )

                buffer.append(row)
                if len(buffer) >= chunksize:
                    frame = pd.DataFrame(buffer, columns=header, dtype=str).fillna("")
                    total_rows += len(frame)
                    yield frame, {
                        "encoding": encoding,
                        "delimiter": "\t",
                        "header_row_1based": header_line,
                        "data_rows_in_chunk": len(frame),
                        "data_rows_emitted_before_chunk": total_rows - len(frame),
                        "rows_shorter_than_header": short_rows,
                        "rows_longer_than_header": long_rows,
                        "parser_mode": "streaming csv.QUOTE_NONE",
                    }
                    buffer = []

            if header is None:
                raise ValueError("No tabular data could be detected in the SAP export.")
            if buffer:
                frame = pd.DataFrame(buffer, columns=header, dtype=str).fillna("")
                total_rows += len(frame)
                yield frame, {
                    "encoding": encoding,
                    "delimiter": "\t",
                    "header_row_1based": header_line,
                    "data_rows_in_chunk": len(frame),
                    "data_rows_emitted_before_chunk": total_rows - len(frame),
                    "rows_shorter_than_header": short_rows,
                    "rows_longer_than_header": long_rows,
                    "parser_mode": "streaming csv.QUOTE_NONE",
                }
        finally:
            try:
                text_stream.detach()
            except Exception:
                pass
    finally:
        if close_stream:
            binary.close()


def parse_sap_unicode_xls(file_bytes: bytes) -> tuple[pd.DataFrame, dict]:
    """Compatibility wrapper for existing non-large-file callers/tests."""
    chunks = []
    metadata = {}
    for frame, meta in iter_sap_unicode_chunks(io.BytesIO(file_bytes), chunksize=25_000, expected_columns=None):
        chunks.append(frame)
        metadata = meta
    if not chunks:
        raise ValueError("No data rows were found after the header.")
    df = pd.concat(chunks, ignore_index=True)
    metadata["data_rows_retained"] = len(df)
    metadata["parser_mode"] = "streaming csv.QUOTE_NONE (compatibility wrapper)"
    return df, metadata
