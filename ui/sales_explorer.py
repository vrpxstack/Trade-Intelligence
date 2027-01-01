"""Sales Data Explorer — fast single-pass queries, fragment isolation, and modern charts."""
from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from core.excel_export_service import dataframe_to_excel_bytes
from core.parsing_utils import dataframe_to_safe_csv_bytes
from core.sales_analytics_service import (
    get_sales_rows,
    normalize_all_sales_batches,
    save_sector_mapping,
)
from ui.cache import (
    cached_cleaner_validation_review,
    cached_hana_sync_status,
    cached_sales_breakdown,
    cached_sales_comparison,
    cached_sales_dashboard_bundle,
    cached_sales_filter_options,
    cached_sales_meta,
    cached_sales_row_count,
    cached_sector_mappings,
    clear_sales_caches,
    db_key,
)
from ui.charts import (
    horizontal_ranked_bar_chart,
    monthly_trend_chart,
    period_comparison_chart,
)
from ui.components import (
    clamp_page_number,
    render_chart_header,
    render_empty_state,
    render_filter_chips,
    render_html_table,
    render_kpi_grid,
    render_page_header,
    render_plotly,
    render_section_header,
    run_fragment,
)
from ui.export_panel import render_sales_custom_export_panel
from ui.formatting import format_indian_compact, format_indian_number, show_dataframe
from ui.theme import PALETTE


def _clear_sales_caches() -> None:
    """Retained alias imported by app.py / legacy callers."""
    clear_sales_caches()


def _active_filter_chips(filters: dict) -> list[str]:
    chips = []
    if filters.get("start_date") or filters.get("end_date"):
        chips.append(f"{filters.get('start_date') or '…'} → {filters.get('end_date') or '…'}")
    label_map = {
        "division": "Division",
        "branch": "Branch",
        "product_family": "Family",
        "sector": "Sector",
        "sale_type": "Type",
        "sale_nature": "Nature",
        "sale_category": "Category",
    }
    for key, label in label_map.items():
        vals = filters.get(key) or []
        if vals:
            summary = ", ".join(vals[:2]) + (f" +{len(vals) - 2}" if len(vals) > 2 else "")
            chips.append(f"{label}: {summary}")
    for key, label in (("product_search", "Code"), ("customer_search", "Customer"), ("invoice_search", "Invoice")):
        val = str(filters.get(key) or "").strip()
        if val:
            chips.append(f"{label} starts '{val}'")
    chips.append(f"Basis: {filters.get('value_basis', 'Amount')}")
    return chips


@run_fragment
def _render_top_products_fragment(key: str, filters: dict, value_basis: str) -> None:
    head_l, head_r = st.columns([3, 1])
    with head_l:
        render_chart_header("Top product families", f"Ranked by {value_basis} · share of displayed top group")
    with head_r:
        top_n = st.radio(
            "Show product families",
            [5, 10],
            horizontal=True,
            index=0,
            format_func=lambda n: f"Top {n}",
            key="sales_top_product_families",
            label_visibility="collapsed",
        )
    product_data = pd.DataFrame(cached_sales_breakdown(key, "product_family", filters, top_n))
    if product_data.empty:
        render_empty_state("No product families match", "Adjust sidebar filters and click Apply filters.")
        return
    product_data = product_data.rename(columns={"dimension": "Product Family"})
    render_plotly(
        horizontal_ranked_bar_chart(
            product_data,
            "Product Family",
            "sales_value",
            invoices_col="invoices",
            color=PALETTE["teal"],
        ),
        key=f"sales_top_families_{top_n}",
    )


@run_fragment
def _render_period_comparison_fragment(key: str, filters: dict, months: list[str], value_basis: str) -> None:
    render_section_header(
        "Month-on-Month / Year-on-Year comparison",
        "Compare the selected month against the prior month or same month last year.",
    )
    if not months:
        render_empty_state("No dated records", "No monthly periods match the active filters.")
        return

    c1, c2 = st.columns([1, 1])
    selected_month = c1.selectbox(
        "Select month",
        months,
        index=len(months) - 1,
        key="sales_comparison_month",
    )
    mode = c2.radio(
        "Comparison period",
        ["MoM", "YoY"],
        horizontal=True,
        format_func=lambda x: "Month-on-Month" if x == "MoM" else "Year-on-Year",
        key="sales_comparison_mode",
    )
    comp = cached_sales_comparison(key, filters, selected_month, mode)
    sv = comp["sales_value"]
    change_pct = sv["change_pct"]
    if change_pct is None:
        delta_text, delta_dir = "No prior base", "flat"
    elif change_pct > 0:
        delta_text, delta_dir = f"{change_pct:+.2f}%", "up"
    elif change_pct < 0:
        delta_text, delta_dir = f"{change_pct:+.2f}%", "down"
    else:
        delta_text, delta_dir = "0.00%", "flat"

    render_kpi_grid(
        [
            {
                "label": f"Selected · {comp['current_period']}",
                "value": format_indian_compact(sv["current"]),
                "sub": format_indian_number(sv["current"], 2),
                "accent": "navy",
            },
            {
                "label": f"Previous · {comp['previous_period']}",
                "value": format_indian_compact(sv["previous"]),
                "sub": format_indian_number(sv["previous"], 2),
                "accent": "slate",
            },
            {
                "label": "Absolute change",
                "value": format_indian_compact(sv["change"]),
                "sub": format_indian_number(sv["change"], 2),
                "delta": delta_text,
                "delta_dir": delta_dir,
                "accent": "success" if delta_dir == "up" else ("danger" if delta_dir == "down" else "slate"),
            },
        ],
        columns=3,
    )

    chart_col, table_col = st.columns([1, 1.35])
    with chart_col:
        render_plotly(
            period_comparison_chart(
                comp["current_period"],
                sv["current"],
                comp["previous_period"],
                sv["previous"],
                value_label=value_basis,
            ),
            key=f"sales_comp_chart_{mode}",
        )
    with table_col:
        qcomp = pd.DataFrame(comp["quantity_by_uom"])
        if not qcomp.empty:
            qcomp = qcomp.rename(columns={
                "uom": "UOM",
                "current": "Current Qty",
                "previous": "Previous Qty",
                "change": "Change",
                "change_pct": "Change %",
            })
            render_html_table(
                qcomp,
                caption="Quantity comparison by UOM (unlike units are never combined)",
                numeric_cols=("Current Qty", "Previous Qty", "Change", "Change %"),
                decimals_map={"Change %": 2},
            )
        else:
            st.caption("No UOM quantities available for the selected comparison periods.")


@run_fragment
def _render_transaction_details_fragment(key: str, filters: dict) -> None:
    render_section_header(
        "Filtered transaction details",
        "Line items are queried only when expanded and are paginated directly in SQLite.",
    )
    matching_rows = cached_sales_row_count(key, filters)
    st.caption(f"{format_indian_number(matching_rows, 0)} matching item line(s).")
    show_details = st.checkbox("Load transaction details", value=False, key="sales_show_details")
    if not show_details:
        return
    if matching_rows == 0:
        render_empty_state("No matching item lines", "Relax one or more sidebar filters to view line details.")
        return

    c1, c2, c3 = st.columns([1, 1, 1])
    page_size = c1.selectbox("Rows per page", [100, 250, 500, 1000], index=0, key="sales_page_size")
    total_pages = max(1, (matching_rows + page_size - 1) // page_size)
    if "sales_page_num" in st.session_state:
        st.session_state["sales_page_num"] = clamp_page_number(st.session_state["sales_page_num"], total_pages)
    page = c2.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1, key="sales_page_num")
    raw_mode = c3.checkbox("Raw sortable numbers", value=False, key="sales_raw_numbers")

    result_df = pd.DataFrame(get_sales_rows(filters, limit=page_size, offset=(page - 1) * page_size))
    show_dataframe(result_df, raw_numeric=raw_mode, use_container_width=True, hide_index=True, height=440)
    if not result_df.empty:
        dl1, dl2 = st.columns([1, 1])
        dl1.download_button(
            "Download page (CSV)",
            dataframe_to_safe_csv_bytes(result_df),
            f"sales_details_page_{page}.csv",
            "text/csv",
            key="sales_dl_page_csv",
        )
        dl2.download_button(
            "Download page (Excel)",
            dataframe_to_excel_bytes(result_df, sheet_name="Sales Details"),
            f"sales_details_page_{page}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="sales_dl_page_xlsx",
        )


def render_sales_explorer() -> None:
    key = db_key()
    meta = cached_sales_meta(key)
    shared_mode = meta.get("mode") == "shared_hana"
    total_lines = meta["total_lines"]
    pending = meta["pending_rows"]
    active_batches = meta["active_batches"]
    review_rows = meta["review_rows"]
    cancelled_rows = meta.get("cancelled_rows", 0)

    badges = (
        [("Shared HANA DB · Live RO", "teal"), ("SAP Cleaner v7", "navy"), ("No currency conversion", "slate")]
        if shared_mode
        else [("Standalone DB", "navy"), ("SAP Cleaner v7", "navy"), ("No currency conversion", "slate")]
    )
    if pending > 0:
        badges.append((f"{format_indian_number(pending, 0)} awaiting cleaning", "warning"))
    elif review_rows > 0:
        badges.append((f"{format_indian_number(review_rows, 0)} flagged review", "warning"))
    if shared_mode and cancelled_rows > 0:
        badges.append((f"{format_indian_number(cancelled_rows, 0)} cancelled excluded", "slate"))

    render_page_header(
        "Sales Data Explorer",
        "Live read-only analytics over SAP-Daily-Sales-Automation's consolidated SQLite facts with Indian numbering."
        if shared_mode
        else "Filter-driven analytics directly over cleaner-backed SQLite sales facts with Indian numbering and UOM-safe totals.",
        badges=badges,
    )

    if shared_mode:
        sync = cached_hana_sync_status(key) or {}
        latest = sync.get("latest_run") or {}
        latest_status = latest.get("status") or "No runs yet"
        if latest_status == "FAILED":
            st.warning(
                f"Latest scheduled HANA extraction failed ({latest.get('from_date')} → {latest.get('to_date')}): "
                f"{latest.get('error_text') or 'See SAP-Daily-Sales-Automation logs.'} "
                "Showing the last committed snapshot."
            )
        elif latest:
            fy_text = ", ".join(sync.get("fy_labels") or []) or "—"
            completed_at = latest.get("completed_at") or latest.get("started_at") or "—"
            st.caption(
                f"Latest HANA pull: **{latest_status}** ({latest.get('from_date')} → {latest.get('to_date')}) · "
                f"Completed: `{completed_at}` · FYs loaded: {fy_text} · "
                f"Reversal events: {format_indian_number(sync.get('cancellation_events', 0), 0)}"
            )

    render_kpi_grid(
        [
            {"label": "Active sales lines", "value": format_indian_number(total_lines, 0), "accent": "navy"},
            {
                "label": "Awaiting cleaning",
                "value": format_indian_number(pending, 0),
                "accent": "warning" if pending > 0 else "success",
            },
            {
                "label": "Completed HANA runs" if shared_mode else "Active SAP batches",
                "value": format_indian_number(active_batches, 0),
                "accent": "teal",
            },
            {
                "label": "Flagged for review",
                "value": format_indian_number(review_rows, 0),
                "sub": f"{format_indian_number(cancelled_rows, 0)} cancelled excluded" if shared_mode else None,
                "accent": "warning" if review_rows > 0 else "success",
            },
        ],
        columns=4,
    )

    if shared_mode:
        with st.expander("Data source — managed by SAP-Daily-Sales-Automation", expanded=(total_lines == 0)):
            st.info(
                "This workspace is connected read-only to the shared SQLite database. "
                "Run SAP HANA extractions and incremental cleaning in **SAP-Daily-Sales-Automation** (sole writer); "
                "dashboards auto-refresh on the next interaction after a pull commits."
            )
    else:
        with st.expander("SAP Sales Cleaner — prepare / refresh data", expanded=(total_lines == 0 or pending > 0)):
            st.write(
                "SAP Item-wise Sales is processed using the saved SAP_Sales_Cleaner_v7_Faster rules. "
                "Original imported rows remain unchanged; cleaned facts and validation results are stored separately."
            )
            if active_batches == 0:
                st.info("Import an SAP Item-wise Sales file in Data Management → Import Centre first.")
            else:
                if st.button("Run SAP Sales Cleaner", type="primary"):
                    with st.spinner("Cleaning and validating SAP sales batches…"):
                        try:
                            results = normalize_all_sales_batches()
                            clear_sales_caches()
                            added = sum(r["rows_normalized"] for r in results if not r.get("already_current"))
                            reviews = sum(r.get("rows_review", 0) for r in results)
                            st.success(
                                f"Cleaner completed. {format_indian_number(added, 0)} rows refreshed/processed; "
                                f"{format_indian_number(reviews, 0)} rows flagged for review."
                            )
                            st.rerun()
                        except Exception as exc:
                            st.error(f"SAP Sales Cleaner failed: {exc}")
                st.caption("Duplicate invoice/code/batch combinations and GST or total mismatches are flagged, never deleted.")

    if total_lines == 0:
        render_empty_state(
            "No cleaner-processed sales data yet",
            "Import an SAP Item-wise Sales file or run SAP Sales Cleaner above to unlock analytics.",
        )
        return

    options = cached_sales_filter_options(key)
    min_date, max_date = meta["min_date"], meta["max_date"]

    with st.sidebar:
        st.subheader("Sales filters")
        if st.button("Clear all filters", key="sales_clear_all"):
            for fk in (
                "sales_date_range", "sales_division", "sales_branch", "sales_product_search",
                "sales_product_family", "sales_customer_search", "sales_sector", "sales_sale_type",
                "sales_sale_nature", "sales_sale_category", "sales_invoice_search", "sales_value_basis",
                "sales_filters_applied",
            ):
                st.session_state.pop(fk, None)
            st.rerun()

        with st.form("sales_filters"):
            if min_date and max_date:
                date_range = st.date_input(
                    "Invoice date range",
                    value=(date.fromisoformat(min_date), date.fromisoformat(max_date)),
                    min_value=date.fromisoformat(min_date),
                    max_value=date.fromisoformat(max_date),
                    key="sales_date_range",
                )
                if isinstance(date_range, tuple) and len(date_range) == 2:
                    start_date, end_date = date_range
                else:
                    start_date = end_date = date_range
            else:
                start_date = end_date = None

            value_basis = st.selectbox(
                "Sales value basis",
                ["Amount", "Total Amount"],
                help="Amount excludes GST; Total Amount includes GST as supplied by SAP after cleaner validation.",
                key="sales_value_basis",
            )
            division = st.multiselect("Division", options.get("division", []), key="sales_division")
            branch = st.multiselect("Branch", options.get("branch", []), key="sales_branch")
            product_family = st.multiselect("Product family", options.get("product_family", []), key="sales_product_family")
            product_search = st.text_input("Product code starts with", placeholder="e.g. P-100", key="sales_product_search")
            customer_search = st.text_input("Customer name starts with", placeholder="Enter customer prefix", key="sales_customer_search")
            sector = st.multiselect("Sector", options.get("sector", []), key="sales_sector")
            sale_type = st.multiselect("Sale type", options.get("sale_type", []), help="Domestic / Export", key="sales_sale_type")
            sale_nature = st.multiselect("Sale nature", options.get("sale_nature", []), help="Commercial / Sample", key="sales_sale_nature")
            sale_category = st.multiselect("Sale category", options.get("sale_category", []), key="sales_sale_category")
            invoice_search = st.text_input("Invoice number starts with", key="sales_invoice_search")
            apply_filters = st.form_submit_button("Apply filters", type="primary")

    current_filters = {
        "start_date": start_date, "end_date": end_date,
        "division": division, "branch": branch, "product_search": product_search,
        "product_family": product_family, "customer_search": customer_search,
        "sector": sector, "sale_type": sale_type, "sale_nature": sale_nature,
        "sale_category": sale_category, "invoice_search": invoice_search,
        "value_basis": value_basis,
    }
    if apply_filters or "sales_filters_applied" not in st.session_state:
        st.session_state["sales_filters_applied"] = current_filters
    filters = st.session_state["sales_filters_applied"]
    value_basis = filters.get("value_basis", "Amount")

    render_filter_chips(_active_filter_chips(filters))

    bundle = cached_sales_dashboard_bundle(key, filters)
    summary = bundle["summary"]
    amount = summary["total_amount"] if value_basis == "Total Amount" else summary["sales_amount"]

    render_kpi_grid(
        [
            {"label": "Sales lines", "value": format_indian_number(summary["line_count"] or 0, 0), "accent": "navy"},
            {"label": "Invoices", "value": format_indian_number(summary["invoice_count"] or 0, 0), "accent": "teal"},
            {"label": "Customers", "value": format_indian_number(summary["customer_count"] or 0, 0), "accent": "slate"},
            {
                "label": f"Sales value ({value_basis})",
                "value": format_indian_compact(amount or 0),
                "sub": format_indian_number(amount or 0, 2),
                "accent": "navy",
            },
        ],
        columns=4,
    )
    st.caption("Values retain the SAP source report's numeric basis. No currency conversion is applied.")

    matching_rows = cached_sales_row_count(key, filters)
    render_sales_custom_export_panel(
        key=key,
        filters=filters,
        bundle=bundle,
        matching_rows=matching_rows,
        get_top_families_fn=lambda: pd.DataFrame(cached_sales_breakdown(key, "product_family", filters, 10)).rename(
            columns={"dimension": "Product Family"}
        ),
        get_detail_rows_fn=lambda lim: pd.DataFrame(get_sales_rows(filters, limit=lim, offset=0)),
    )

    quantity_rows = bundle["quantities"]
    if quantity_rows:
        render_section_header("Quantity by unit of measurement", "Unlike UOMs are never added together.", level=3)
        q_cards = []
        for item in quantity_rows[:8]:
            q = float(item["quantity"] or 0)
            q_cards.append({
                "label": f"Qty ({item['uom']})",
                "value": format_indian_number(q, 2 if q % 1 else 0),
                "sub": f"{format_indian_number(item['item_lines'], 0)} lines",
                "accent": "teal",
            })
        render_kpi_grid(q_cards, columns=min(4, len(q_cards)))
        if len(quantity_rows) > 8:
            with st.expander(f"All {len(quantity_rows)} UOMs", expanded=False):
                qdf = pd.DataFrame(quantity_rows).rename(columns={"uom": "UOM", "quantity": "Quantity", "item_lines": "Item Lines"})
                render_html_table(qdf, numeric_cols=("Quantity", "Item Lines"), decimals_map={"Item Lines": 0})

    left, right = st.columns([1.2, 1])
    monthly_rows = bundle["monthly"]
    with left:
        render_chart_header("Monthly sales trend", f"{value_basis} · dashed line shows monthly average")
        if monthly_rows:
            monthly_df = pd.DataFrame(monthly_rows).rename(columns={"month": "Month", "sales_value": value_basis})
            render_plotly(
                monthly_trend_chart(monthly_df, "Month", value_basis, invoices_col="invoices", value_label=value_basis),
                key="sales_monthly_trend_chart",
            )
        else:
            render_empty_state("No dated records", "No records with valid invoice dates match these filters.")

    with right:
        render_chart_header("Sales by division", f"Top divisions by {value_basis}")
        division_rows = bundle["divisions"]
        if division_rows:
            div_df = pd.DataFrame(division_rows).rename(columns={"dimension": "Division"})
            render_plotly(
                horizontal_ranked_bar_chart(div_df, "Division", "sales_value", invoices_col="invoices", color=PALETTE["navy"]),
                key="sales_division_chart",
            )
        else:
            render_empty_state("No division breakdown", "Adjust filters to view sales by division.")

    _render_top_products_fragment(key, filters, value_basis)

    st.divider()
    _render_period_comparison_fragment(key, filters, [r["month"] for r in monthly_rows], value_basis)

    st.divider()
    _render_transaction_details_fragment(key, filters)

    st.divider()
    tab_sector, tab_validation = st.tabs(["Sector mapping", "Cleaner validation exceptions"])
    with tab_sector:
        st.caption(
            "Sector is not supplied in SAP Item-wise Sales. Map customer names or product codes to sectors in SQLite; "
            "customer mappings take precedence over product mappings."
        )
        sc1, sc2, sc3 = st.columns([1, 2, 2])
        map_type = sc1.selectbox("Map by", ["CUSTOMER", "PRODUCT"], format_func=lambda x: "Customer" if x == "CUSTOMER" else "Product")
        map_key = sc2.text_input("Exact customer name / product code")
        sector_name = sc3.text_input("Sector name", placeholder="e.g. Cardiology")
        if st.button("Save sector mapping"):
            try:
                save_sector_mapping(map_type, map_key, map_key, sector_name)
                clear_sales_caches()
                st.success("Sector mapping saved.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        mappings = pd.DataFrame(cached_sector_mappings(key))
        if not mappings.empty:
            render_html_table(mappings.rename(columns={
                "mapping_id": "ID",
                "mapping_type": "Type",
                "mapping_key": "Key",
                "mapping_label": "Label",
                "sector_name": "Sector",
            }))

    with tab_validation:
        validation_df = cached_cleaner_validation_review(key)
        if validation_df.empty:
            st.success("No cleaner validation exceptions found.")
        else:
            st.caption(f"Showing up to 1,000 review rows ({format_indian_number(len(validation_df), 0)} loaded).")
            show_dataframe(validation_df, use_container_width=True, hide_index=True)
