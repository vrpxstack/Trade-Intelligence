"""Reusable Custom Excel Export panel with presets, column picker, sheet picker, row limit, and filename."""
from __future__ import annotations

from typing import Callable, Mapping, Sequence

import pandas as pd

from core.excel_export_service import sanitize_filename, sheets_to_excel_bytes
from ui.components import run_fragment
from ui.formatting import format_indian_number

SALES_DETAIL_COLUMNS = [
    "Invoice Date", "Invoice No", "Party Code", "Customer", "Product Code",
    "Family", "HSN", "Quantity", "UOM", "Amount", "CGST", "SGST", "IGST",
    "Total Amount", "Division", "Branch", "Sector", "Sale Classification",
    "Sale Type", "Sale Nature", "Sale Category", "Serial / Batch No.", "AR Credit Memo",
]

SALES_EXPORT_PRESETS: dict[str, list[str]] = {
    "Full Detail": list(SALES_DETAIL_COLUMNS),
    "Finance / GST": [
        "Invoice Date", "Invoice No", "Party Code", "Customer", "HSN", "Quantity",
        "UOM", "Amount", "CGST", "SGST", "IGST", "Total Amount", "Division",
        "Branch", "Sale Type", "Sale Category", "AR Credit Memo",
    ],
    "Sales Overview": [
        "Invoice Date", "Invoice No", "Customer", "Product Code", "Family",
        "Quantity", "UOM", "Amount", "Total Amount", "Division", "Branch",
        "Sector", "Sale Type", "Sale Nature",
    ],
    "Product & Batch": [
        "Invoice Date", "Invoice No", "Product Code", "Family", "HSN",
        "Serial / Batch No.", "Quantity", "UOM", "Amount", "Total Amount", "Branch",
    ],
}

SALES_SUMMARY_SHEETS = [
    "KPI Summary",
    "Monthly Trend",
    "By Division",
    "Top Product Families",
    "Quantity by UOM",
    "Filtered Details",
]

TRANSIT_COLUMNS = [
    "Month",
    "Amount (Excl. GST)",
    "Total Amount (Incl. GST)",
    "Calculated Sum Insured",
    "Invoices",
    "Item Lines",
]

TRANSIT_EXPORT_PRESETS: dict[str, list[str]] = {
    "Full Detail": list(TRANSIT_COLUMNS),
    "Declaration (SI Focus)": [
        "Month", "Total Amount (Incl. GST)", "Calculated Sum Insured", "Invoices",
    ],
    "Excl. GST Summary": [
        "Month", "Amount (Excl. GST)", "Calculated Sum Insured", "Invoices", "Item Lines",
    ],
}

TRANSIT_SHEETS = ["Overview", "Domestic", "Export", "Inter-Branch"]

RECON_COLUMNS = [
    "Invoice No", "Invoice Date", "Party", "Invoice Currency", "Invoice Value",
    "Shipping Bill No", "Shipping Bill Date", "FOB Currency", "Export Bill Value",
    "Reconciliation Status", "Value Difference", "Reviewed",
]

RECON_EXPORT_PRESETS: dict[str, list[str]] = {
    "Full Detail": list(RECON_COLUMNS),
    "Finance Review": [
        "Invoice No", "Invoice Date", "Party", "Invoice Currency", "Invoice Value",
        "Shipping Bill No", "FOB Currency", "Export Bill Value",
        "Reconciliation Status", "Value Difference", "Reviewed",
    ],
    "Mismatch Focus": [
        "Invoice No", "Party", "Invoice Currency", "Invoice Value",
        "Shipping Bill No", "FOB Currency", "Export Bill Value",
        "Reconciliation Status", "Value Difference",
    ],
}


def select_dataframe_columns(df: pd.DataFrame, selected_columns: Sequence[str]) -> pd.DataFrame:
    """Return a copy restricted to existing selected columns in the chosen order."""
    if df is None:
        return pd.DataFrame()
    if not selected_columns:
        return pd.DataFrame(index=df.index)
    present = [col for col in selected_columns if col in df.columns]
    return df[present].copy() if present else pd.DataFrame(index=df.index)


def build_custom_workbook_bytes(
    sheets_spec: Mapping[str, pd.DataFrame],
    selected_sheets: Sequence[str],
    column_filter_sheets: Sequence[str] = (),
    selected_columns: Sequence[str] = (),
) -> tuple[bytes, list[str]]:
    """Build a multi-sheet workbook keeping only selected sheets and columns."""
    chosen: dict[str, pd.DataFrame] = {}
    filter_set = set(column_filter_sheets)
    for name in selected_sheets:
        if name not in sheets_spec:
            continue
        df = sheets_spec[name]
        if name in filter_set:
            df = select_dataframe_columns(df, selected_columns)
        chosen[name] = df
    if not chosen:
        raise ValueError("Select at least one sheet to export.")
    return sheets_to_excel_bytes(chosen), list(chosen.keys())


def _apply_preset(preset_key: str, cols_key: str, presets: Mapping[str, list[str]]) -> None:
    import streamlit as st
    chosen = st.session_state.get(preset_key)
    if chosen in presets:
        st.session_state[cols_key] = list(presets[chosen])


def render_custom_excel_panel(
    *,
    key_prefix: str,
    title: str = "Custom Excel Export",
    columns: Sequence[str],
    presets: Mapping[str, list[str]],
    default_filename: str,
    sheets: Sequence[str] | None = None,
    default_sheets: Sequence[str] | None = None,
    total_available_rows: int | None = None,
    max_row_cap: int = 250_000,
    row_limit_help: str | None = None,
    context_signature: tuple = (),
    build_sheets_fn: Callable[[list[str], list[str], int | None], dict[str, pd.DataFrame]],
    column_label: str = "Detail columns to include",
    expanded: bool = False,
) -> None:
    """Render a compact, lazy, stale-safe Custom Excel Export builder."""
    import streamlit as st
    preset_key = f"{key_prefix}_preset"
    cols_key = f"{key_prefix}_cols"
    sheets_key = f"{key_prefix}_sheets"
    limit_key = f"{key_prefix}_row_limit"
    name_key = f"{key_prefix}_filename"
    bytes_key = f"{key_prefix}_xlsx_bytes"
    sig_key = f"{key_prefix}_xlsx_sig"
    meta_key = f"{key_prefix}_xlsx_meta"

    preset_names = list(presets.keys())
    if preset_key not in st.session_state:
        st.session_state[preset_key] = preset_names[0]
    if cols_key not in st.session_state:
        st.session_state[cols_key] = list(presets[preset_names[0]])
    if sheets is not None and sheets_key not in st.session_state:
        st.session_state[sheets_key] = list(default_sheets if default_sheets is not None else sheets)
    if name_key not in st.session_state:
        st.session_state[name_key] = default_filename

    with st.expander(title, expanded=expanded):
        # Preset pills / radio updates columns safely via on_change before multiselect renders.
        st.radio(
            "Quick preset",
            preset_names,
            horizontal=True,
            key=preset_key,
            on_change=_apply_preset,
            args=(preset_key, cols_key, presets),
        )

        selected_cols = st.multiselect(
            column_label,
            options=list(columns),
            key=cols_key,
        )

        selected_sheets: list[str]
        if sheets is not None:
            selected_sheets = st.multiselect(
                "Sheets to include",
                options=list(sheets),
                key=sheets_key,
            )
        else:
            selected_sheets = ["Data"]

        c_name, c_limit = st.columns([1.6, 1])
        raw_filename = c_name.text_input("File name (.xlsx)", key=name_key)
        safe_filename = sanitize_filename(raw_filename, default=default_filename)

        row_limit: int | None = None
        if total_available_rows is not None and total_available_rows > 0:
            upper = min(int(total_available_rows), int(max_row_cap))
            default_lim = min(upper, int(st.session_state.get(limit_key, upper)))
            if default_lim < 1:
                default_lim = upper
            if limit_key in st.session_state:
                st.session_state[limit_key] = default_lim
            row_limit = int(
                c_limit.number_input(
                    "Max detail rows",
                    min_value=1,
                    max_value=upper,
                    value=default_lim,
                    step=min(1000, upper),
                    help=row_limit_help or f"Up to {format_indian_number(upper, 0)} rows.",
                    key=limit_key,
                )
            )
        else:
            c_limit.caption(f"Output: `{safe_filename}`")

        if not selected_cols and (sheets is None or "Filtered Details" in selected_sheets):
            st.warning("Select at least one column to export.")
            return
        if not selected_sheets:
            st.warning("Select at least one sheet to export.")
            return

        current_sig = (
            context_signature,
            tuple(selected_cols),
            tuple(selected_sheets),
            row_limit,
            safe_filename,
        )

        btn_col, dl_col = st.columns([1, 1.8])
        if btn_col.button("Build Excel (.xlsx)", type="primary", key=f"{key_prefix}_build_btn"):
            with st.spinner(f"Building {safe_filename}…"):
                try:
                    built_sheets = build_sheets_fn(list(selected_cols), list(selected_sheets), row_limit)
                    xlsx_bytes = sheets_to_excel_bytes(built_sheets)
                    row_summary = ", ".join(
                        f"{s}: {format_indian_number(len(df), 0)}" for s, df in built_sheets.items()
                    )
                    st.session_state[bytes_key] = xlsx_bytes
                    st.session_state[sig_key] = current_sig
                    st.session_state[meta_key] = row_summary
                except Exception as exc:
                    st.session_state.pop(bytes_key, None)
                    st.session_state.pop(sig_key, None)
                    st.error(f"Could not build Excel export: {exc}")

        if st.session_state.get(sig_key) == current_sig and st.session_state.get(bytes_key):
            dl_col.download_button(
                f"Download {safe_filename}",
                data=st.session_state[bytes_key],
                file_name=safe_filename,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"{key_prefix}_dl_btn",
            )
            st.caption(f"Ready · {st.session_state.get(meta_key, '')}")
        else:
            dl_col.caption(f"Will save as `{safe_filename}` · click **Build Excel (.xlsx)** when ready.")


@run_fragment
def render_sales_custom_export_panel(
    *,
    key: str,
    filters: dict,
    bundle: dict,
    matching_rows: int,
    get_top_families_fn: Callable[[], pd.DataFrame],
    get_detail_rows_fn: Callable[[int], pd.DataFrame],
) -> None:
    """Custom Excel export builder for Sales Data Explorer (summary sheets + optional Filtered Details)."""
    def _build(selected_cols: list[str], selected_sheets: list[str], row_limit: int | None) -> dict[str, pd.DataFrame]:
        summary = bundle["summary"]
        sheets: dict[str, pd.DataFrame] = {}
        for sheet in selected_sheets:
            if sheet == "KPI Summary":
                sheets[sheet] = pd.DataFrame([
                    {"Metric": "Sales Lines", "Value": summary["line_count"] or 0},
                    {"Metric": "Invoices", "Value": summary["invoice_count"] or 0},
                    {"Metric": "Customers", "Value": summary["customer_count"] or 0},
                    {"Metric": "Amount (Excl. GST)", "Value": round(float(summary["sales_amount"] or 0), 2)},
                    {"Metric": "Total Amount (Incl. GST)", "Value": round(float(summary["total_amount"] or 0), 2)},
                ])
            elif sheet == "Monthly Trend":
                sheets[sheet] = pd.DataFrame(bundle["monthly"])
            elif sheet == "By Division":
                sheets[sheet] = pd.DataFrame(bundle["divisions"]).rename(columns={"dimension": "Division"})
            elif sheet == "Top Product Families":
                sheets[sheet] = get_top_families_fn()
            elif sheet == "Quantity by UOM":
                sheets[sheet] = pd.DataFrame(bundle["quantities"])
            elif sheet == "Filtered Details":
                limit = int(row_limit or min(matching_rows, 250_000))
                raw_df = get_detail_rows_fn(limit) if limit > 0 else pd.DataFrame(columns=SALES_DETAIL_COLUMNS)
                sheets[sheet] = select_dataframe_columns(raw_df, selected_cols)
        return sheets

    filter_sig = str(sorted((k, str(v)) for k, v in filters.items()))
    render_custom_excel_panel(
        key_prefix="sales_custom_xlsx",
        title="Custom Excel Export — choose presets, columns, sheets & filename",
        columns=SALES_DETAIL_COLUMNS,
        presets=SALES_EXPORT_PRESETS,
        default_filename="sales_export",
        sheets=SALES_SUMMARY_SHEETS,
        default_sheets=["KPI Summary", "Monthly Trend", "By Division", "Quantity by UOM"],
        total_available_rows=matching_rows,
        max_row_cap=250_000,
        row_limit_help="Applies when the 'Filtered Details' sheet is selected (capped at 2,50,000 rows).",
        context_signature=(key, filter_sig, matching_rows),
        build_sheets_fn=_build,
        column_label="Columns for 'Filtered Details' sheet",
    )


def render_transit_custom_export_panel(
    *,
    key: str,
    overview_df: pd.DataFrame,
    prepared: Mapping[str, pd.DataFrame],
    si_base: str,
    uplift: bool,
) -> None:
    """Custom Excel export builder for Transit Insurance (sheets + columns + presets + filename)."""
    def _build(selected_cols: list[str], selected_sheets: list[str], _row_limit: int | None) -> dict[str, pd.DataFrame]:
        mapping = {
            "Overview": overview_df,
            "Domestic": prepared["domestic"],
            "Export": prepared["export"],
            "Inter-Branch": prepared["inter_branch"],
        }
        out: dict[str, pd.DataFrame] = {}
        for name in selected_sheets:
            df = mapping.get(name, pd.DataFrame())
            if name == "Overview":
                keep = ["Category"] + [c for c in selected_cols if c != "Month" and c in df.columns]
                out[name] = df[keep].copy() if not df.empty else df
            else:
                out[name] = select_dataframe_columns(df, selected_cols)
        return out

    render_custom_excel_panel(
        key_prefix="ti_custom_xlsx",
        title="Custom Excel Export — choose presets, columns, sheets & filename",
        columns=TRANSIT_COLUMNS,
        presets=TRANSIT_EXPORT_PRESETS,
        default_filename="transit_insurance_summary",
        sheets=TRANSIT_SHEETS,
        default_sheets=TRANSIT_SHEETS,
        context_signature=(key, si_base, bool(uplift), len(prepared["domestic"]), len(prepared["export"]), len(prepared["inter_branch"])),
        build_sheets_fn=_build,
        column_label="Columns to include in category sheets",
    )


def render_recon_custom_export_panel(
    *,
    key: str,
    chosen_status: str,
    total_rec: int,
    get_rows_fn: Callable[[int], pd.DataFrame],
) -> None:
    """Custom Excel export builder for Invoice ↔ Shipping Bill Reconciliation."""
    def _build(selected_cols: list[str], _selected_sheets: list[str], row_limit: int | None) -> dict[str, pd.DataFrame]:
        limit = int(row_limit or min(total_rec, 250_000))
        raw_df = get_rows_fn(limit) if limit > 0 else pd.DataFrame(columns=RECON_COLUMNS)
        return {"Reconciliation": select_dataframe_columns(raw_df, selected_cols)}

    render_custom_excel_panel(
        key_prefix="rec_custom_xlsx",
        title="Custom Excel Export — choose presets, columns, row limit & filename",
        columns=RECON_COLUMNS,
        presets=RECON_EXPORT_PRESETS,
        default_filename=f"reconciliation_{chosen_status.lower()}",
        total_available_rows=total_rec,
        max_row_cap=250_000,
        row_limit_help="Maximum reconciliation rows to include (capped at 2,50,000 rows).",
        context_signature=(key, chosen_status, total_rec),
        build_sheets_fn=_build,
        column_label="Reconciliation columns to include",
    )
