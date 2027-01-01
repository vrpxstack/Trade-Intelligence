"""Transit Insurance workspace — single-scan cached queries and zero-query SI toggles."""
from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from core.excel_export_service import dataframe_to_excel_bytes
from core.parsing_utils import dataframe_to_safe_csv_bytes
from ui.cache import cached_transit_meta, cached_transit_monthly, db_key
from ui.charts import transit_monthly_chart
from ui.components import (
    render_chart_header,
    render_empty_state,
    render_html_table,
    render_kpi_grid,
    render_page_header,
    render_plotly,
    run_fragment,
)
from ui.export_panel import render_transit_custom_export_panel
from ui.formatting import format_indian_compact, format_indian_number

_SECTIONS = (
    ("Domestic (excl. Inter-Branch)", "domestic"),
    ("Export Sales", "export"),
    ("Inter-Branch Sales", "inter_branch"),
)


def _prepare_category_df(rows: list[dict], base_key: str, multiplier: float) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df["sum_insured"] = df[base_key].fillna(0) * multiplier
    df = df.rename(columns={
        "month": "Month",
        "amount_ex_gst": "Amount (Excl. GST)",
        "total_amount_inc_gst": "Total Amount (Incl. GST)",
        "sum_insured": "Calculated Sum Insured",
        "invoice_count": "Invoices",
        "line_count": "Item Lines",
    })
    for col in ("Amount (Excl. GST)", "Total Amount (Incl. GST)", "Calculated Sum Insured"):
        df[col] = df[col].round(2)
    return df[["Month", "Amount (Excl. GST)", "Total Amount (Incl. GST)", "Calculated Sum Insured", "Invoices", "Item Lines"]]


def _render_category_table(df: pd.DataFrame, file_slug: str) -> None:
    if df.empty:
        render_empty_state("No sales records match", "Adjust date range, division, or branch filters above.")
        return
    totals = {
        "Month": "Total",
        "Amount (Excl. GST)": format_indian_number(df["Amount (Excl. GST)"].sum(), 2),
        "Total Amount (Incl. GST)": format_indian_number(df["Total Amount (Incl. GST)"].sum(), 2),
        "Calculated Sum Insured": format_indian_number(df["Calculated Sum Insured"].sum(), 2),
        "Invoices": format_indian_number(int(df["Invoices"].sum()), 0),
        "Item Lines": format_indian_number(int(df["Item Lines"].sum()), 0),
    }
    render_html_table(
        df,
        numeric_cols=("Amount (Excl. GST)", "Total Amount (Incl. GST)", "Calculated Sum Insured", "Invoices", "Item Lines"),
        financial_cols=("Amount (Excl. GST)", "Total Amount (Incl. GST)", "Calculated Sum Insured"),
        decimals_map={"Invoices": 0, "Item Lines": 0},
        totals=totals,
    )
    d1, d2 = st.columns([1, 1])
    d1.download_button(
        f"Download {file_slug.replace('_', ' ')} (CSV)",
        dataframe_to_safe_csv_bytes(df),
        f"transit_insurance_{file_slug}.csv",
        "text/csv",
        key=f"ti_dl_{file_slug}",
    )
    d2.download_button(
        f"Download {file_slug.replace('_', ' ')} (Excel)",
        dataframe_to_excel_bytes(df, sheet_name=file_slug.replace("_", " ").title()),
        f"transit_insurance_{file_slug}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"ti_dl_{file_slug}_xlsx",
    )


@run_fragment
def _render_si_workbench(data: dict, key: str = "") -> None:
    c1, c2, c3 = st.columns([1.4, 1.3, 0.9])
    si_base = c1.selectbox(
        "Invoice value basis for SI",
        ["Amount (Excl. GST)", "Total Amount (Incl. GST)"],
        index=1,
        help="Choose which invoice value the insurance uplift is applied to.",
        key="ti_si_basis",
    )
    uplift = c2.toggle(
        "Apply Invoice + 10% for Sum Insured",
        value=True,
        help="When enabled, SI = selected invoice value × 1.10. Stored sales values remain unchanged.",
        key="ti_si_uplift",
    )
    chart_mode = c3.radio(
        "Chart view",
        ["Stacked", "Grouped"],
        horizontal=True,
        index=0,
        key="ti_chart_mode",
    )

    multiplier = 1.10 if uplift else 1.0
    base_key = "amount_ex_gst" if si_base.startswith("Amount") else "total_amount_inc_gst"
    st.caption(
        f"Formula: Sum Insured = {'selected invoice value × 1.10' if uplift else 'selected invoice value'} "
        f"· Basis: {si_base} · Controls recalculate instantly in memory with zero database queries."
    )

    prepared = {key: _prepare_category_df(data.get(key, []), base_key, multiplier) for _, key in _SECTIONS}
    cat_si = {
        key: float(df["Calculated Sum Insured"].sum()) if not df.empty else 0.0
        for key, df in prepared.items()
    }
    total_si = sum(cat_si.values())

    render_kpi_grid(
        [
            {
                "label": "Domestic SI",
                "value": format_indian_compact(cat_si["domestic"]),
                "sub": format_indian_number(cat_si["domestic"], 2),
                "accent": "navy",
            },
            {
                "label": "Export SI",
                "value": format_indian_compact(cat_si["export"]),
                "sub": format_indian_number(cat_si["export"], 2),
                "accent": "teal",
            },
            {
                "label": "Inter-Branch SI",
                "value": format_indian_compact(cat_si["inter_branch"]),
                "sub": format_indian_number(cat_si["inter_branch"], 2),
                "accent": "warning",
            },
            {
                "label": "Combined Total SI",
                "value": format_indian_compact(total_si),
                "sub": format_indian_number(total_si, 2),
                "accent": "success",
            },
        ],
        columns=4,
    )

    has_any = any(not df.empty for df in prepared.values())
    if has_any:
        overview_df = pd.DataFrame([
            {
                "Category": title,
                "Amount (Excl. GST)": round(float(prepared[key]["Amount (Excl. GST)"].sum()), 2) if not prepared[key].empty else 0.0,
                "Total Amount (Incl. GST)": round(float(prepared[key]["Total Amount (Incl. GST)"].sum()), 2) if not prepared[key].empty else 0.0,
                "Calculated Sum Insured": round(float(prepared[key]["Calculated Sum Insured"].sum()), 2) if not prepared[key].empty else 0.0,
                "Invoices": int(prepared[key]["Invoices"].sum()) if not prepared[key].empty else 0,
                "Item Lines": int(prepared[key]["Item Lines"].sum()) if not prepared[key].empty else 0,
            }
            for title, key in _SECTIONS
        ])
        render_transit_custom_export_panel(
            key=key,
            overview_df=overview_df,
            prepared=prepared,
            si_base=si_base,
            uplift=uplift,
        )
        render_chart_header(
            "Monthly Calculated Sum Insured by category",
            f"{chart_mode} · {'Invoice + 10%' if uplift else 'Invoice value'} ({si_base})",
        )
        render_plotly(
            transit_monthly_chart(
                prepared,
                value_col="Calculated Sum Insured",
                metric_label="Calculated Sum Insured",
                stacked=(chart_mode == "Stacked"),
            ),
            key=f"ti_monthly_chart_{chart_mode}",
        )

    tab_dom, tab_exp, tab_ib = st.tabs([title for title, _ in _SECTIONS])
    with tab_dom:
        _render_category_table(prepared["domestic"], "domestic")
    with tab_exp:
        _render_category_table(prepared["export"], "export")
    with tab_ib:
        _render_category_table(prepared["inter_branch"], "inter_branch")


def render_transit_insurance() -> None:
    key = db_key()
    meta = cached_transit_meta(key)

    render_page_header(
        "Transit Insurance",
        "Month-wise sales and Sum Insured summaries from cleaned SQLite facts in a single scan.",
        badges=[("Excl. Marketing & Bank Charges", "navy"), ("Includes Samples", "teal")],
    )

    if not meta["count"]:
        render_empty_state(
            "No cleaned sales data available",
            "Run SAP Sales Cleaner from Sales Data Explorer (or import an SAP Item-wise Sales file) first.",
        )
        return

    min_date, max_date = meta["min_date"], meta["max_date"]
    with st.form("transit_insurance_filters"):
        c1, c2, c3 = st.columns(3)
        if min_date and max_date:
            date_range = c1.date_input(
                "Invoice date range",
                value=(date.fromisoformat(min_date), date.fromisoformat(max_date)),
                min_value=date.fromisoformat(min_date),
                max_value=date.fromisoformat(max_date),
            )
            if isinstance(date_range, tuple) and len(date_range) == 2:
                start_date, end_date = date_range
            else:
                start_date = end_date = date_range
        else:
            start_date = end_date = None
        division = c2.multiselect("Division", meta["division"])
        branch = c3.multiselect("Branch", meta["branch"])
        apply = st.form_submit_button("Apply filters", type="primary")

    filters = (
        str(start_date) if start_date else None,
        str(end_date) if end_date else None,
        tuple(division),
        tuple(branch),
    )
    if apply or "transit_filters" not in st.session_state:
        st.session_state["transit_filters"] = filters
    s_date, e_date, div_tuple, br_tuple = st.session_state["transit_filters"]

    data = cached_transit_monthly(key, s_date, e_date, div_tuple, br_tuple)
    _render_si_workbench(data, key=key)

    st.info(
        "Currency limitation: SAP Item-wise Sales does not contain a currency field. These totals retain the source "
        "report's numeric value basis and are not currency-converted. Confirm the applicable policy valuation basis "
        "before using the calculated SI for declarations."
    )
