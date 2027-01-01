"""Reusable dataframe interface to SAP Sales Cleaner v7 Faster.

Cleaning/classification/validation rules are carried forward from the standalone
SAP_Sales_Cleaner_v7_Faster.py source. This module does not write Excel files.
"""
"""
SAP Sales Excel Cleaner
-----------------------
Select an SAP sales Excel/CSV file from anywhere on your PC.
Creates:
  1) <source>_cleaned.xlsx     - 25 selected/calculated columns as an Excel Table
  2) <source>_validation.xlsx  - row-level validation results and exceptions

Requirements:
    python -m pip install pandas xlsxwriter

For genuine binary .xls files only:
    pip install python-calamine xlrd

SAP Unicode text exports saved with an .xls extension are read directly.
"""

import hashlib
import json
from pathlib import Path
import re
import math


import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from datetime import datetime


TARGET_COLUMNS = [
    "Document Type",
    "Party Code",
    "Party Name",
    "Sale Classification",  # calculated: Inter-Branch Sale / Commercial Sale
    "Branch",
    "Invoice No",
    "Sale Type",             # calculated from invoice prefix and customer credit memos
    "Sale Nature",           # calculated: Sample / Commercial
    "Sale Category",         # calculated from Code: Scrap Sales / Marketing / Commercial
    "Invoice Date",
    "Invoice Month",
    "Code",
    "Family",
    "HSNcode",
    "Serial/Batch No.",
    "Quantity",
    "UOM",
    "Amount",
    "CGSTAmt",
    "CGSTRate",
    "SGSTAmt",
    "SGSTRate",
    "IGSTAmt",
    "IGSTRate",
    "Total GST Rate",       # calculated
    "Total Amount",
    "Division",
    "AR Credit Memo No & dt",
]

SOURCE_REQUIRED = [c for c in TARGET_COLUMNS if c not in ("Invoice Month", "Total GST Rate", "Sale Classification", "Sale Type", "Sale Nature", "Sale Category")]
# Source-only fields used for Sale Category classification; not included in final output.
CATEGORY_SOURCE_COLUMNS = ["PARTY ORDER NO", "SO No", "SO Date", "PI NO", "PI Date"]
SOURCE_REQUIRED.extend(CATEGORY_SOURCE_COLUMNS)

TEXT_COLUMNS = [
    "Document Type", "Party Code", "Party Name", "Branch",
    "Invoice No", "Code", "Family", "HSNcode", "Serial/Batch No.", "UOM",
    "Division", "AR Credit Memo No & dt",
]
NUMERIC_COLUMNS = [
    "Quantity", "Amount", "CGSTAmt", "CGSTRate", "SGSTAmt", "SGSTRate",
    "IGSTAmt", "IGSTRate", "Total Amount",
]
GST_COMPONENTS = [
    ("CGST", "CGSTRate", "CGSTAmt"),
    ("SGST", "SGSTRate", "SGSTAmt"),
    ("IGST", "IGSTRate", "IGSTAmt"),
]


def clean_header(value):
    """Normalize header names for matching without changing output labels."""
    return re.sub(r"[^a-z0-9]", "", str(value).strip().lower())


def to_text(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    if text.lower() in ("nan", "none", "nat"):
        return None
    return re.sub(r"\s+", " ", text)


def to_number(value):
    """Convert numeric-looking Excel/CSV values; return None if blank/invalid."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text.lower() in ("nan", "none", "nat"):
        return None
    text = text.replace(",", "").replace("₹", "").strip()
    if text.endswith("%"):
        text = text[:-1].strip()
    # Support accounting-style negative values, e.g. (125.50)
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    try:
        return float(text)
    except ValueError:
        return None


def is_zero(value):
    return value is not None and abs(value) < 1e-9


def to_text_series(s):
    """Vectorised equivalent of s.map(to_text): same results, far faster."""
    missing = s.isna()
    t = s.astype(str).str.strip().str.replace(r"\s+", " ", regex=True)
    t = t.astype(object)
    t[missing | t.str.lower().isin(("nan", "none", "nat"))] = None
    return t


def to_number_series(s):
    """Vectorised equivalent of s.map(to_number). Returns float64 with NaN for blanks/invalid."""
    result = pd.to_numeric(s, errors="coerce").astype("float64")
    # Slow path only for values the fast parser rejected (commas, %, rupee sign, (123) negatives).
    todo = result.isna() & s.notna()
    if todo.any():
        t = (
            s[todo].astype(str).str.strip()
            .str.replace(",", "", regex=False)
            .str.replace("\u20b9", "", regex=False)
            .str.strip()
            .str.replace(r"%$", "", regex=True)
            .str.strip()
            .str.replace(r"^\((.*)\)$", r"-\1", regex=True)
        )
        result.loc[todo] = pd.to_numeric(t, errors="coerce").to_numpy()
    result = result.where(np.isfinite(result), np.nan)
    return result


def read_source(path):
    """
    Read native Excel files, CSV files, and SAP Unicode text exports.

    SAP Unicode tab-delimited exports delegate to the same streaming parser used
    by Trade Intelligence. The function concatenates parser chunks only because
    the standalone Excel-cleaner workflow requires a full DataFrame; the
    application importer consumes the same iterator without concatenation.
    """
    from pathlib import Path
    import csv
    from io import StringIO
    from importers.sap_unicode_parser import iter_sap_unicode_chunks

    path = Path(path)
    with open(path, "rb") as fh:
        head = fh.read(8192)

    # Native .xlsx/.xlsm files are ZIP containers.
    if head.startswith(b"PK"):
        try:
            return pd.read_excel(path, sheet_name=0, dtype=object, engine="calamine")
        except Exception:
            return pd.read_excel(path, sheet_name=0, dtype=object, engine="openpyxl")

    # Genuine binary .xls files use the OLE Compound File signature.
    if head.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        errors = []
        for engine in ("calamine", "xlrd"):
            try:
                return pd.read_excel(path, sheet_name=0, dtype=object, engine=engine)
            except Exception as exc:
                errors.append(f"{engine}: {exc}")
        raise ValueError(
            "This appears to be a genuine binary .xls workbook but could not be opened. "
            "Install readers with:\npython -m pip install python-calamine xlrd\n\n"
            + "\n".join(errors)
        )

    # SAP text exports are tab-delimited. Delegate decoding and tokenization to
    # the same streaming implementation used by the application importer.
    if b"\t" in head:
        frames = [
            frame
            for frame, _meta in iter_sap_unicode_chunks(
                path, chunksize=25_000, expected_columns=None
            )
        ]
        if not frames:
            raise ValueError("The selected file contains no data rows.")
        return pd.concat(frames, ignore_index=True)

    # Retain the standalone cleaner's non-SAP delimited-text and HTML fallbacks.
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16", "utf-16-le"]
    elif raw.startswith(b"\xef\xbb\xbf"):
        encodings = ["utf-8-sig", "utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252", "latin1", "utf-16-le"]

    decoded = None
    encoding_used = None
    for encoding in encodings:
        try:
            candidate = raw.decode(encoding)
            if candidate.count("\x00") > max(2, len(candidate) // 10):
                continue
            decoded = candidate.lstrip("\ufeff").replace("\x00", "")
            encoding_used = encoding
            break
        except (UnicodeDecodeError, UnicodeError):
            continue

    if decoded is None:
        raise ValueError("Could not decode the file as a supported text encoding.")

    decoded = decoded.replace("\r\n", "\n").replace("\r", "\n")
    nonempty_lines = [line for line in decoded.splitlines() if line.strip()]
    if not nonempty_lines:
        raise ValueError("The selected file is empty.")

    sample = "\n".join(nonempty_lines[:12])
    delimiter_counts = {
        ";": sample.count(";"),
        ",": sample.count(","),
        "|": sample.count("|"),
    }
    delimiter = max(delimiter_counts, key=delimiter_counts.get)
    if delimiter_counts[delimiter] > 0:
        try:
            parsed = pd.read_csv(
                StringIO(decoded), sep=delimiter, dtype=object, engine="python",
                keep_default_na=False, quoting=csv.QUOTE_MINIMAL, on_bad_lines="error",
            )
            if parsed.shape[1] > 1:
                return parsed
        except Exception as exc:
            raise ValueError(
                f"Text file detected ({encoding_used}), but parsing failed "
                f"with delimiter {repr(delimiter)}: {exc}"
            )

    lower_sample = decoded[:5000].lower()
    if "<html" in lower_sample or "<!doctype html" in lower_sample or "<table" in lower_sample:
        try:
            tables = pd.read_html(StringIO(decoded), header=0)
            if tables:
                return tables[0].astype(object)
        except Exception as exc:
            raise ValueError("HTML table detected but could not be read: " + str(exc))

    raise ValueError(
        f"The file was decoded as text ({encoding_used}), but no supported "
        "column delimiter was detected."
    )



def apply_excel_table(path, sheet_name, table_name):
    wb = load_workbook(path)
    ws = wb[sheet_name]
    if ws.max_row >= 2 and ws.max_column >= 1:
        ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
        tab = Table(displayName=table_name, ref=ref)
        tab.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        ws.add_table(tab)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 30
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    for col_cells in ws.columns:
        letter = col_cells[0].column_letter
        header = str(col_cells[0].value or "")
        max_len = max((len(str(c.value)) if c.value is not None else 0) for c in col_cells[:250])
        ws.column_dimensions[letter].width = min(max(max_len + 2, len(header) + 2, 12), 32)
    wb.save(path)



def write_fast_excel_table(dataframe, output_path, sheet_name, table_name):
    """
    Write an Excel Table with XlsxWriter. This avoids openpyxl's slow
    cell-by-cell save and the previous second pass that reopened/saved
    the workbook only to apply formatting.
    """
    import datetime
    import numpy as np
    import xlsxwriter

    row_count, col_count = dataframe.shape
    if row_count + 1 > 1_048_576:
        raise ValueError(
            f"{output_path.name} has {row_count:,} data rows, exceeding Excel's "
            "1,048,575-row worksheet limit."
        )

    workbook = xlsxwriter.Workbook(str(output_path), {
        "constant_memory": False,
        "strings_to_urls": False,
        "strings_to_formulas": False,
    })
    try:
        worksheet = workbook.add_worksheet(sheet_name)
        header_format = workbook.add_format({
            "bold": True, "font_color": "white", "bg_color": "#1F4E78",
            "text_wrap": True, "valign": "vcenter",
        })
        date_format = workbook.add_format({"num_format": "dd-mm-yyyy"})
        money_format = workbook.add_format({"num_format": '#,##0.00;-#,##0.00'})
        rate_format = workbook.add_format({"num_format": "General"})
        text_format = workbook.add_format({"num_format": "@"})

        headers = [str(c) for c in dataframe.columns]
        # Header-only table, then typed column writes. Calling write_string /
        # write_number directly skips XlsxWriter's per-cell type dispatch, and the
        # column-wise conversion replaces the old per-cell pd.isna/isinstance loop.
        worksheet.add_table(0, 0, row_count, col_count - 1, {
            "name": table_name,
            "style": "Table Style Medium 2",
            "autofilter": True,
            "columns": [{"header": h} for h in headers],
        })
        for col_num, name in enumerate(dataframe.columns):
            col = dataframe[name]
            if pd.api.types.is_datetime64_any_dtype(col):
                values = [None if v is pd.NaT else v.to_pydatetime() for v in col]
                writer = worksheet.write_datetime
            else:
                # astype(object) yields native Python scalars; NaN/NaT -> None.
                values = col.astype(object).where(col.notna(), None).tolist()
                if pd.api.types.is_bool_dtype(col):
                    writer = worksheet.write_boolean
                elif pd.api.types.is_numeric_dtype(col):
                    writer = worksheet.write_number
                elif all(type(v) is str for v in values if v is not None):
                    writer = worksheet.write_string
                else:
                    writer = worksheet.write  # mixed types: let XlsxWriter decide
            for row_num, value in enumerate(values, start=1):
                if value is not None:
                    writer(row_num, col_num, value)
        worksheet.freeze_panes(1, 0)
        worksheet.set_row(0, 30, header_format)

        # Set useful widths and number formats without reopening the workbook.
        for col_num, header in enumerate(headers):
            sample = dataframe.iloc[:min(row_count, 300), col_num]
            sample_lengths = [
                len(str(v)) for v in sample.tolist()
                if v is not None and not pd.isna(v)
            ]
            width = min(max([len(header) + 2] + sample_lengths + [12]), 32)
            worksheet.set_column(col_num, col_num, width)

            if header == "Invoice Date":
                worksheet.set_column(col_num, col_num, width, date_format)
            elif header in (
                "Quantity", "Amount", "CGSTAmt", "SGSTAmt",
                "IGSTAmt", "Total Amount", "Reconciliation Difference",
            ):
                worksheet.set_column(col_num, col_num, width, money_format)
            elif header in ("CGSTRate", "SGSTRate", "IGSTRate", "Total GST Rate"):
                worksheet.set_column(col_num, col_num, width, rate_format)
            elif header in TEXT_COLUMNS or header in (
                "Invoice No", "Party Code", "Code", "HSNcode",
                "Serial/Batch No.", "AR Credit Memo No & dt",
            ):
                worksheet.set_column(col_num, col_num, width, text_format)

        worksheet.set_default_row(15)
    finally:
        workbook.close()



SAP_CLEANER_VERSION = "SAP_Sales_Cleaner_v7_Faster"

DEFAULT_CLEANER_RULES = {
    "export_invoice_prefixes": ("EXP-",),
    "interbranch_company_prefixes": (),
    "sample_customer_names": ("sales & distribution",),
    "export_sample_suffix": "export",
    "scrap_item_prefixes": ("SCP",),
    "marketing_item_prefixes": ("MKT",),
}


def _normalize_prefixes(values, fallback=(), upper=False):
    items = fallback if values is None else values
    normalized = []
    for item in items:
        if item is None:
            continue
        text = re.sub(r"\s+", " ", str(item).strip())
        if text:
            normalized.append(text.upper() if upper else text.casefold())
    return tuple(dict.fromkeys(normalized))


def _is_shared_rules_format(profile) -> bool:
    if not isinstance(profile, dict):
        return False
    if "interbranch_party_pattern" in profile or "scrap_code_prefix" in profile or "marketing_code_prefix" in profile:
        return False
    return any(
        key in profile
        for key in (
            "interbranch_company_prefixes",
            "export_sample_suffix",
            "scrap_item_prefixes",
            "marketing_item_prefixes",
        )
    )


def normalize_cleaner_rules(rules=None):
    """Match SAP-Daily-Sales-Automation cleaner_engine.normalize_cleaner_rules() verbatim."""
    cfg = rules or {}
    export_suffix = re.sub(
        r"\s+", " ", str(cfg.get("export_sample_suffix", DEFAULT_CLEANER_RULES["export_sample_suffix"])).strip()
    ).casefold()
    return {
        "export_invoice_prefixes": _normalize_prefixes(
            cfg.get("export_invoice_prefixes"),
            DEFAULT_CLEANER_RULES["export_invoice_prefixes"],
            upper=True,
        ),
        "interbranch_company_prefixes": _normalize_prefixes(
            cfg.get("interbranch_company_prefixes"),
            DEFAULT_CLEANER_RULES["interbranch_company_prefixes"],
            upper=False,
        ),
        "sample_customer_names": set(
            _normalize_prefixes(
                cfg.get("sample_customer_names"),
                DEFAULT_CLEANER_RULES["sample_customer_names"],
                upper=False,
            )
        ),
        "export_sample_suffix": export_suffix,
        "scrap_item_prefixes": _normalize_prefixes(
            cfg.get("scrap_item_prefixes"),
            DEFAULT_CLEANER_RULES["scrap_item_prefixes"],
            upper=True,
        ),
        "marketing_item_prefixes": _normalize_prefixes(
            cfg.get("marketing_item_prefixes"),
            DEFAULT_CLEANER_RULES["marketing_item_prefixes"],
            upper=True,
        ),
    }


def cleaner_rules_hash(rules=None) -> str:
    """Deterministic SHA-256 matching SAP-Daily-Sales-Automation cleaner_rules_hash()."""
    normalized = normalize_cleaner_rules(rules)
    serializable = {
        k: sorted(v) if isinstance(v, (set, frozenset)) else (list(v) if isinstance(v, tuple) else v)
        for k, v in sorted(normalized.items())
    }
    raw = json.dumps(serializable, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_company_patterns(company_prefixes, export_sample_suffix):
    """Compile inter-branch and export-sample regexes matching cleaner_engine._build_company_patterns()."""
    if not company_prefixes:
        return None, None
    company_alt = "|".join(
        r"\s+".join(re.escape(word) for word in prefix.split())
        for prefix in company_prefixes
    )
    legal_entity = r"(?:pvt\s*\.?\s*ltd\.?|private\s+limited)"
    if export_sample_suffix:
        suffix_pat = r"\s+".join(re.escape(word) for word in export_sample_suffix.split())
        export_sample_pat = rf"^(?:{company_alt})\s+{legal_entity}\s*-\s*{suffix_pat}$"
        interbranch_pat = (
            rf"^(?!(?:{company_alt})\s+{legal_entity}\s*-\s*{suffix_pat}$)"
            rf"(?:{company_alt})\s+{legal_entity}(?:\s*-\s*.+)?$"
        )
        return interbranch_pat, export_sample_pat
    interbranch_pat = rf"^(?:{company_alt})\s+{legal_entity}(?:\s*-\s*.+)?$"
    return interbranch_pat, None

_ISO_DATE_PREFIX_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}(?:[T\s].*)?$")


def parse_invoice_dates(series):
    """Parse ISO YYYY-MM-DD/YYYY/MM/DD strictly as Y-M-D and non-ISO strings day-first."""
    parsed = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    non_null = series.notna()
    if not non_null.any():
        return parsed
    text = series.loc[non_null].astype(str).str.strip()
    is_iso = text.str.match(_ISO_DATE_PREFIX_RE)
    if is_iso.any():
        parsed.loc[text.index[is_iso]] = pd.to_datetime(
            text.loc[is_iso], errors="coerce", dayfirst=False, format="mixed"
        )
    if (~is_iso).any():
        parsed.loc[text.index[~is_iso]] = pd.to_datetime(
            text.loc[~is_iso], errors="coerce", dayfirst=True, format="mixed"
        )
    return parsed


def clean_dataframe(df, profile):
    """Return (cleaned_dataframe, validation_dataframe) using SAP Cleaner v7 rules."""
    if df.empty:
        raise ValueError("The selected file contains no data rows.")

    # Match source columns without depending on capitalization/spaces.
    source_map = {}
    for col in df.columns:
        source_map[clean_header(col)] = col

    missing = [
        col for col in SOURCE_REQUIRED
        if clean_header(col) not in source_map
    ]
    if missing:
        raise ValueError(
            "These required source columns were not found:\n\n"
            + "\n".join(missing)
            + "\n\nPlease check that the first row contains the expected headers."
        )

    # Build output in the exact requested order.
    out = pd.DataFrame(index=df.index)
    for col in SOURCE_REQUIRED:
        source_col = source_map[clean_header(col)]
        out[col] = df[source_col]

    # Normalize text fields; keep identifiers as text.
    for col in TEXT_COLUMNS:
        out[col] = to_text_series(out[col])

    # Classify inter-branch, export, sample, and category using shared_cleaner_rules.json
    # (preferred, matching SAP-Daily-Sales-Automation) or legacy sap_sales_cleaner_profile.json.
    shared_mode = _is_shared_rules_format(profile)
    active_rules = normalize_cleaner_rules(profile) if shared_mode else None

    party_name_normalized = (
        out["Party Name"].fillna("").astype(str).str.strip().str.casefold()
    )
    export_sample_pattern = None
    if shared_mode:
        interbranch_pattern, export_sample_pattern = _build_company_patterns(
            active_rules["interbranch_company_prefixes"],
            active_rules["export_sample_suffix"],
        )
        is_interbranch = (
            party_name_normalized.str.match(interbranch_pattern, case=False, na=False)
            if interbranch_pattern else pd.Series(False, index=out.index)
        )
    else:
        interbranch_pattern = profile.get("interbranch_party_pattern", "")
        is_interbranch = (
            party_name_normalized.str.match(interbranch_pattern, case=False, na=False)
            if interbranch_pattern else pd.Series(False, index=out.index)
        )
        exclusions = {str(x).strip().casefold() for x in profile.get("interbranch_exclusions", [])}
        if exclusions:
            is_interbranch = is_interbranch & ~party_name_normalized.isin(exclusions)
    out["Sale Classification"] = is_interbranch.map({
        True: "Inter-Branch Sale",
        False: "Commercial Sale",
    })

    # Initial Sale Type classification from invoice number.
    invoice_prefix = (
        out["Invoice No"].fillna("").astype(str).str.strip().str.upper()
    )
    export_prefixes = (
        active_rules["export_invoice_prefixes"]
        if shared_mode
        else tuple(str(x).strip().upper() for x in profile.get("export_invoice_prefixes", []) if str(x).strip())
    )
    is_export_invoice = invoice_prefix.str.startswith(export_prefixes) if export_prefixes else pd.Series(False, index=out.index)
    out["Sale Type"] = is_export_invoice.map({
        True: "Export",
        False: "Domestic",
    })

    # If a customer has at least one export invoice, classify that
    # customer's A/R Credit Memo documents as Export as well.
    # Party Code is used as the customer key (rather than display name).
    export_customer_codes = set(
        out.loc[
            is_export_invoice & out["Party Code"].notna()
            & out["Party Code"].astype(str).str.strip().ne(""),
            "Party Code",
        ].astype(str).str.strip()
    )
    document_type_normalized = (
        out["Document Type"].fillna("").astype(str).str.strip().str.casefold()
    )
    party_code_normalized = (
        out["Party Code"].fillna("").astype(str).str.strip()
    )
    is_customer_credit_memo = (
        document_type_normalized.eq("a/r credit memo")
        & party_code_normalized.isin(export_customer_codes)
    )
    out.loc[is_customer_credit_memo, "Sale Type"] = "Export"

    # Classify Sample sales (export-sample entities + configured sample customer names).
    # Matching is case-insensitive and ignores leading/trailing/repeated spaces.
    normalized_party_name = (
        out["Party Name"].fillna("").astype(str).str.strip().str.casefold()
    )  # whitespace already collapsed by to_text_series
    if shared_mode:
        is_export_sample = (
            party_name_normalized.str.match(export_sample_pattern, case=False, na=False)
            if export_sample_pattern else pd.Series(False, index=out.index)
        )
        is_sample_customer = is_export_sample | normalized_party_name.isin(active_rules["sample_customer_names"])
    else:
        sample_customer_names = {str(x).strip().casefold() for x in profile.get("sample_customer_names", [])}
        is_sample_customer = normalized_party_name.isin(sample_customer_names)
    out["Sale Nature"] = is_sample_customer.map({
        True: "Sample",
        False: "Commercial",
    })

    # Categorize sales from item Code and source-document reference fields.
    item_code = out["Code"].fillna("").astype(str).str.strip().str.upper()
    family = out["Family"].fillna("").astype(str).str.strip()
    party_order_no = out["PARTY ORDER NO"].fillna("").astype(str).str.strip()
    so_no = out["SO No"].fillna("").astype(str).str.strip()
    so_date = out["SO Date"].fillna("").astype(str).str.strip()
    pi_no = out["PI NO"].fillna("").astype(str).str.strip()
    pi_date = out["PI Date"].fillna("").astype(str).str.strip()

    code_blank = item_code.eq("")
    family_blank = family.eq("")
    no_code_or_family = code_blank & family_blank

    out["Sale Category"] = "Commercial"
    if shared_mode:
        if active_rules["scrap_item_prefixes"]:
            out.loc[item_code.str.startswith(active_rules["scrap_item_prefixes"]), "Sale Category"] = "Scrap Sales"
        if active_rules["marketing_item_prefixes"]:
            out.loc[item_code.str.startswith(active_rules["marketing_item_prefixes"]), "Sale Category"] = "Marketing"
    else:
        scrap_prefix = str(profile.get("scrap_code_prefix", "")).strip().upper()
        marketing_prefix = str(profile.get("marketing_code_prefix", "")).strip().upper()
        if scrap_prefix:
            out.loc[item_code.str.startswith(scrap_prefix), "Sale Category"] = "Scrap Sales"
        if marketing_prefix:
            out.loc[item_code.str.startswith(marketing_prefix), "Sale Category"] = "Marketing"

    # Blank Code and Family with a Party Order No. indicates Bank Charges.
    is_bank_charge = no_code_or_family & party_order_no.ne("")
    out.loc[is_bank_charge, "Sale Category"] = "Bank Charges"

    # Blank Code and Family with no Party Order / SO / PI references indicates Marketing.
    no_document_references = (
        party_order_no.eq("") & so_no.eq("") & so_date.eq("")
        & pi_no.eq("") & pi_date.eq("")
    )
    is_unreferenced_marketing = no_code_or_family & no_document_references
    out.loc[is_unreferenced_marketing, "Sale Category"] = "Marketing"

    # Convert numeric fields while retaining invalid/blank values as blanks.
    for col in NUMERIC_COLUMNS:
        out[col] = to_number_series(out[col])

    # Date conversion (ISO Y-M-D strictly, non-ISO day-first) and derived Invoice Month.
    parsed_dates = parse_invoice_dates(out["Invoice Date"])
    out["Invoice Date"] = parsed_dates
    out["Invoice Month"] = parsed_dates.dt.strftime("%b-%Y")
    out.loc[parsed_dates.isna(), "Invoice Month"] = None

    # Vectorized validation: avoids slow Python iteration over every transaction.
    n = len(out)
    issue_lists = [[] for _ in range(n)]
    component_status = {}

    # Required identity/date checks.
    required_cols = ("Invoice No", "Invoice Date", "Party Code", "Party Name", "HSNcode")
    for col in required_cols:
        values = out[col]
        missing = values.isna()
        if values.dtype == object:
            missing = missing | values.astype(str).str.strip().eq("")
        for i in missing.to_numpy().nonzero()[0]:
            issue_lists[i].append(f"Missing {col}")

    # Validate each GST component. GST amount is authoritative:
    # if amount is zero, cleaned GST rate is forced to zero.
    corrected_rates = {rate: out[rate].copy() for _, rate, _ in GST_COMPONENTS}
    for label, rate_col, amount_col in GST_COMPONENTS:
        rate = pd.to_numeric(out[rate_col], errors="coerce")
        amount = pd.to_numeric(out[amount_col], errors="coerce")
        rate_missing = rate.isna()
        amount_missing = amount.isna()
        amount_zero = amount.abs().lt(1e-9) & ~amount_missing
        rate_zero = rate.abs().lt(1e-9) & ~rate_missing
        amount_nonzero = ~amount_zero & ~amount_missing

        status = pd.Series("Pass", index=out.index, dtype=object)
        status.loc[amount_missing] = "Review - GST amount blank"
        corrected = amount_zero & (rate_missing | ~rate_zero)
        status.loc[corrected] = "Corrected - rate set to 0"
        status.loc[amount_nonzero & rate_missing] = "Review - GST rate blank"
        status.loc[amount_nonzero & rate_zero] = "Review - rate is 0"
        component_status[label] = status

        corrected_rates[rate_col] = corrected_rates[rate_col].where(~amount_zero, 0.0)

        for i in amount_missing.to_numpy().nonzero()[0]:
            issue_lists[i].append(f"{label}: GST amount blank")
        for i in corrected.to_numpy().nonzero()[0]:
            issue_lists[i].append(
                f"{label}: amount is 0 but rate was blank/non-zero; rate set to 0"
            )
        for i in (amount_nonzero & rate_missing).to_numpy().nonzero()[0]:
            issue_lists[i].append(f"{label}: GST amount is non-zero but rate is blank")
        for i in (amount_nonzero & rate_zero).to_numpy().nonzero()[0]:
            issue_lists[i].append(f"{label}: GST amount is non-zero but rate is 0")

    # Flag nonblank source values that could not be converted to numbers.
    for col in NUMERIC_COLUMNS:
        source_col = source_map[clean_header(col)]
        original = df[source_col]
        converted_missing = out[col].isna()
        original_nonblank = original.notna() & original.astype(str).str.strip().ne("")
        invalid = converted_missing & original_nonblank
        for i in invalid.to_numpy().nonzero()[0]:
            issue_lists[i].append(f"Invalid numeric value in {col}")

    # Negative values are retained, but flagged.
    for col in ("Quantity", "Amount", "Total Amount"):
        negative = out[col].notna() & out[col].lt(0)
        for i in negative.to_numpy().nonzero()[0]:
            issue_lists[i].append(f"Negative {col} retained")

    # Build report columns in bulk.
    validation = pd.DataFrame({
        "Source Excel Row": range(2, n + 2),
        "Invoice No": out["Invoice No"].to_numpy(),
        "Invoice Date": out["Invoice Date"].to_numpy(),
        "Party Code": out["Party Code"].to_numpy(),
        "Code": out["Code"].to_numpy(),
        "Serial/Batch No.": out["Serial/Batch No."].to_numpy(),
        "CGST Validation": component_status["CGST"].to_numpy(),
        "SGST Validation": component_status["SGST"].to_numpy(),
        "IGST Validation": component_status["IGST"].to_numpy(),
        "Validation Status": ["Review" if x else "Pass" for x in issue_lists],
        "Validation Details": ["; ".join(x) for x in issue_lists],
        "Original CGSTRate": out["CGSTRate"].to_numpy(),
        "Original SGSTRate": out["SGSTRate"].to_numpy(),
        "Original IGSTRate": out["IGSTRate"].to_numpy(),
    })

    # Apply authoritative GST amount correction to the cleaned output.
    for rate_col, values in corrected_rates.items():
        out[rate_col] = values

    # Calculated total GST rate, after rate corrections.
    out["Total GST Rate"] = out[["CGSTRate", "SGSTRate", "IGSTRate"]].fillna(0).sum(axis=1)

    # Reorder exactly as specified (Total GST Rate after IGSTRate).
    out = out[TARGET_COLUMNS]

    # Duplicate and reconciliation checks (vectorized).
    duplicate_key = ["Invoice No", "Code", "Serial/Batch No."]
    duplicate_mask = out.duplicated(subset=duplicate_key, keep=False)
    validation["Duplicate Invoice/Item"] = duplicate_mask.to_numpy()

    if duplicate_mask.any():
        validation.loc[duplicate_mask, "Validation Status"] = "Review"
        validation.loc[duplicate_mask, "Validation Details"] = (
            validation.loc[duplicate_mask, "Validation Details"].fillna("").astype(str)
            .str.strip("; ") + "; Duplicate invoice/code/batch combination retained"
        ).str.strip("; ")

    expected = out[["Amount", "CGSTAmt", "SGSTAmt", "IGSTAmt"]].sum(axis=1, min_count=1)
    actual = out["Total Amount"]
    difference = actual - expected
    comparable = expected.notna() & actual.notna()
    validation["Reconciliation Difference"] = difference.where(comparable)
    mismatch = comparable & difference.abs().gt(0.01)

    if mismatch.any():
        validation.loc[mismatch, "Validation Status"] = "Review"
        validation.loc[mismatch, "Validation Details"] = (
            validation.loc[mismatch, "Validation Details"].fillna("").astype(str)
            .str.strip("; ")
            + "; Total Amount reconciliation difference: "
            + difference.loc[mismatch].map(lambda x: f"{x:.2f}")
        ).str.strip("; ")

    # Add a clear validation outcome summary.
    validation["Validation Status"] = validation["Validation Status"].fillna("Pass")

    return out, validation
