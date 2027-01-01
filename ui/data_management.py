"""Data Management workspace — tabbed, cached, and fragment-isolated."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from config import SOURCE_TYPES
from core.database import get_connection, is_shared_hana_db
from core.import_service import import_uploaded_file
from core.normalization_service import normalize_all_supported_batches
from core.excel_export_service import dataframe_to_excel_bytes
from core.parsing_utils import dataframe_to_safe_csv_bytes
from core.reconciliation_service import get_reconciliation_rows, reconcile_all
from core.validation_service import validate_all_batches
from ui.cache import (
    cached_batches,
    cached_normalization_stats,
    cached_reconciliation_count,
    cached_reconciliation_overview,
    cached_reconciliation_statuses,
    clear_all_data_caches,
    clear_data_management_caches,
    db_key,
)
from ui.charts import status_breakdown_chart
from ui.components import (
    clamp_page_number,
    render_chart_header,
    render_empty_state,
    render_html_table,
    render_kpi_grid,
    render_page_header,
    render_plotly,
    render_section_header,
    run_fragment,
)
from ui.export_panel import render_recon_custom_export_panel
from ui.formatting import format_indian_number, show_dataframe
from ui.theme import APP_VERSION


def _accepted_extensions(source_type: str) -> list[str]:
    if source_type in {"SAP Item-wise Sales", "SAP Export Sales"}:
        return ["xls"]
    if source_type == "Utilization Report":
        return ["xlsx", "csv", "txt"]
    return ["xlsx"]


def _render_import_tab() -> None:
    render_section_header(
        "Import source report",
        "SAP Item-wise Sales is streamed in 25,000-row chunks with atomic cleaner & validation persistence.",
    )
    left, right = st.columns([1, 2])
    source_type = left.selectbox("Select source", list(SOURCE_TYPES.keys()))
    if source_type == "SAP Item-wise Sales" and is_shared_hana_db():
        st.info(
            "Connected to shared HANA database: **SAP-Daily-Sales-Automation** is the sole automated writer "
            "for SAP Item-wise Sales. Use this uploader only for non-HANA sources or emergency manual archives."
        )
    accepted = _accepted_extensions(source_type)
    uploaded = right.file_uploader(
        f"Upload {source_type} ({', '.join('.' + x for x in accepted)})",
        type=accepted,
    )

    if uploaded is not None and st.button("Import and validate", type="primary"):
        try:
            if source_type in {"SAP Item-wise Sales", "SAP Export Sales"}:
                import_progress = st.progress(0, text="Preparing SAP import…")
                import_status = st.empty()

                def update_import_progress(state):
                    processed = state.get("processed", 0)
                    accepted_cnt = state.get("accepted", 0)
                    rejected_cnt = state.get("rejected", 0)
                    dup_cnt = state.get("duplicates", 0)
                    import_status.caption(
                        f"{state.get('stage', 'Importing')} · "
                        f"{format_indian_number(processed, 0)} rows scanned · "
                        f"{format_indian_number(accepted_cnt, 0)} accepted · "
                        f"{format_indian_number(rejected_cnt, 0)} rejected · "
                        f"{format_indian_number(dup_cnt, 0)} duplicates"
                    )
                    total = state.get("total")
                    fraction = min(0.99, processed / total) if total else min(0.95, processed / (processed + 25_000))
                    label = format_indian_number(processed, 0) + (
                        f" / {format_indian_number(total, 0)} rows" if total else " rows processed"
                    )
                    import_progress.progress(fraction, text=label)

                result = import_uploaded_file(
                    source_type,
                    uploaded.name,
                    uploaded,
                    chunksize=25_000,
                    progress_callback=update_import_progress,
                )
                import_progress.progress(1.0, text="Import completed")
            else:
                with st.spinner(f"Importing {uploaded.name}…"):
                    result = import_uploaded_file(source_type, uploaded.name, uploaded)

            if not result.get("duplicate"):
                clear_all_data_caches()

            st.session_state["last_import_result"] = {
                "source_type": source_type,
                "duplicate": bool(result.get("duplicate")),
                "batch_id": result["batch_id"],
                "accepted": result.get("accepted", 0),
                "rejected": result.get("rejected", 0),
                "duplicates": result.get("duplicates", 0),
                "elapsed_seconds": result.get("elapsed_seconds"),
                "metadata": result.get("metadata"),
                "columns": result.get("columns", []),
                "preview": result.get("preview"),
            }
            if not result.get("duplicate"):
                st.rerun()
        except Exception as exc:
            if source_type in {"SAP Item-wise Sales", "SAP Export Sales"}:
                st.error(
                    "SAP import failed and was rolled back. No partial batch or cleaned records were committed. "
                    f"Details: {exc}"
                )
            else:
                st.error(f"Import failed: {exc}")

    last_import = st.session_state.get("last_import_result")
    if last_import:
        if last_import["duplicate"]:
            st.warning(
                f"This exact file was already imported as batch #{last_import['batch_id']}. No duplicate rows were added."
            )
        else:
            st.success(
                f"Imported {format_indian_number(last_import['accepted'], 0)} rows as batch #{last_import['batch_id']}. "
                f"Rejected: {format_indian_number(last_import['rejected'], 0)}; "
                f"duplicates: {format_indian_number(last_import['duplicates'], 0)}."
            )
        details = []
        if last_import["elapsed_seconds"] is not None:
            details.append(f"Duration: {last_import['elapsed_seconds']:.2f} s")
        if last_import["metadata"]:
            details.append(f"Parser details: {last_import['metadata']}")
        if details:
            st.caption(" · ".join(details))
        if last_import["source_type"] == "SAP Item-wise Sales" and not last_import["duplicate"]:
            st.info(
                "SAP Sales Cleaner v7 (with cross-chunk parity checks) was applied during import. "
                "Sales Explorer and Transit Insurance now read the refreshed SQLite facts."
            )
        if last_import["columns"]:
            with st.expander(f"Detected columns ({len(last_import['columns'])})", expanded=False):
                st.code(" | ".join(last_import["columns"]))
        if last_import["preview"] is not None and not last_import["preview"].empty:
            render_section_header("Import preview", level=3)
            show_dataframe(last_import["preview"], use_container_width=True, hide_index=True)


def _render_history_tab(batches: pd.DataFrame) -> None:
    render_section_header(
        "Import history & batch lifecycle",
        "Voiding a batch retains raw source rows verbatim while excluding it from analytics, validation, and reconciliation.",
    )
    if batches.empty:
        render_empty_state(
            "No files imported yet",
            "Switch to the Import Centre tab to upload SAP, EDIS, IRM, or Utilization source reports.",
        )
        return

    display_batches = batches.rename(columns={
        "batch_id": "Batch ID",
        "source_type": "Source",
        "file_name": "File Name",
        "imported_at": "Imported At",
        "row_count": "Rows",
        "status": "Status",
    })
    if len(display_batches) <= 40:
        render_html_table(display_batches, numeric_cols=("Batch ID", "Rows"), decimals_map={"Batch ID": 0, "Rows": 0})
    else:
        show_dataframe(display_batches, use_container_width=True, hide_index=True)

    render_section_header("Void or restore batch", level=3)
    batch_options = {
        f"Batch {r.batch_id} · {r.source_type} · {r.file_name} · {r.status}": int(r.batch_id)
        for r in batches.itertuples()
    }
    c1, c2 = st.columns([2, 2])
    selected_label = c1.selectbox("Select batch", list(batch_options.keys()), key="batch_lifecycle_select")
    selected_batch_id = batch_options[selected_label]
    selected_status = str(batches.loc[batches["batch_id"] == selected_batch_id, "status"].iloc[0])
    batch_reason = c2.text_input("Reason for status change (required)", key="batch_lifecycle_reason")

    if selected_status != "VOIDED":
        if st.button("Void selected batch", type="secondary"):
            if not batch_reason.strip():
                st.error("Enter a reason before voiding a batch.")
            else:
                with get_connection() as conn:
                    conn.execute("UPDATE source_batches SET status='VOIDED' WHERE batch_id=?", (selected_batch_id,))
                    conn.execute(
                        "INSERT INTO audit_events(entity_type,entity_id,action,reason) VALUES(?,?,?,?)",
                        ("source_batch", str(selected_batch_id), "VOIDED", batch_reason.strip()),
                    )
                clear_all_data_caches()
                st.success("Batch voided. Raw records are retained and excluded from active workflows.")
                st.rerun()
    else:
        if st.button("Restore selected batch", type="secondary"):
            if not batch_reason.strip():
                st.error("Enter a reason before restoring a batch.")
            else:
                with get_connection() as conn:
                    conn.execute("UPDATE source_batches SET status='IMPORTED' WHERE batch_id=?", (selected_batch_id,))
                    conn.execute(
                        "INSERT INTO audit_events(entity_type,entity_id,action,reason) VALUES(?,?,?,?)",
                        ("source_batch", str(selected_batch_id), "RESTORED", batch_reason.strip()),
                    )
                clear_all_data_caches()
                st.success("Batch restored.")
                st.rerun()


def _render_validation_tab(batches: pd.DataFrame) -> None:
    render_section_header(
        "Structural data validation",
        "Checks imported source rows for missing or invalid invoices, dates, currencies, and amounts without modifying raw data.",
    )
    if batches.empty:
        render_empty_state("No batches to validate", "Import source files first from the Import Centre tab.")
        return

    if st.button("Run validation across all active batches", type="primary"):
        with st.spinner("Scanning imported records. Large SAP files may take a little while…"):
            try:
                st.session_state["validation_results"] = validate_all_batches()
            except Exception as exc:
                st.error(f"Validation failed: {exc}")

    results = st.session_state.get("validation_results")
    if not results:
        st.caption("Click the button above to run structural checks on active batches.")
        return

    summary = [
        {
            "Batch": r["batch_id"],
            "Source": r["source_type"],
            "Expected": r["expected_rows"],
            "Scanned": r["scanned_rows"],
            "Unique Invoices": r["unique_invoice_numbers"] if r["invoice_field"] else "N/A",
            "Missing Invoice": r["missing_invoice"] if r["invoice_field"] else "N/A",
            "Missing Date": r["missing_date"],
            "Invalid Date": r["invalid_date"],
            "Missing Currency": r["missing_currency"],
            "Missing Amount": r["missing_amount"],
            "Invalid Amount": r["invalid_amount"],
        }
        for r in results
    ]
    render_section_header("Validation summary", level=3)
    render_html_table(
        pd.DataFrame(summary),
        numeric_cols=("Batch", "Expected", "Scanned", "Missing Date", "Invalid Date", "Missing Currency", "Missing Amount", "Invalid Amount"),
        decimals_map={c: 0 for c in ("Batch", "Expected", "Scanned", "Missing Date", "Invalid Date", "Missing Currency", "Missing Amount", "Invalid Amount")},
    )

    render_section_header("Detailed batch inspection", level=3)
    options = {f"Batch {r['batch_id']} · {r['source_type']} · {r['file_name']}": i for i, r in enumerate(results)}
    selected = st.selectbox("Select batch to inspect", list(options.keys()))
    r = results[options[selected]]

    render_kpi_grid(
        [
            {"label": "Rows scanned", "value": format_indian_number(r["scanned_rows"], 0), "accent": "navy"},
            {
                "label": "Unique invoices",
                "value": format_indian_number(r["unique_invoice_numbers"], 0) if r["invoice_field"] else "N/A",
                "accent": "teal",
            },
            {
                "label": "Repeated invoices",
                "value": format_indian_number(r["repeated_invoice_numbers"], 0) if r["invoice_field"] else "N/A",
                "accent": "slate",
            },
            {
                "label": "Issue samples",
                "value": format_indian_number(len(r["issue_samples"]), 0),
                "accent": "warning" if r["issue_samples"] else "success",
            },
        ],
        columns=4,
    )

    if r["invoice_field"] == "Invoice No" and r["source_type"] == "SAP Item-wise Sales":
        st.info(
            "Repeated invoice numbers are expected in SAP Item-wise Sales because one invoice can contain "
            "multiple item lines. They are reported for visibility, not automatically classified as duplicates."
        )
    if r["source_type"] == "IRM Report":
        st.info(
            "IRM records are remittance-level records and do not contain invoice numbers. "
            "Invoice-level matching is intentionally not tested here."
        )

    if r["currencies"]:
        cur_df = pd.DataFrame([{"Currency": k, "Rows": v} for k, v in sorted(r["currencies"].items())])
        render_html_table(cur_df, caption="Currency distribution", numeric_cols=("Rows",), decimals_map={"Rows": 0})
    else:
        st.caption("No currency field is configured for this source.")

    if r["issue_samples"]:
        issues_df = pd.DataFrame(r["issue_samples"])
        show_dataframe(issues_df, use_container_width=True, hide_index=True)
        v1, v2 = st.columns([1, 1])
        v1.download_button(
            "Download issue samples (CSV)",
            data=dataframe_to_safe_csv_bytes(issues_df),
            file_name=f"validation_issues_batch_{r['batch_id']}.csv",
            mime="text/csv",
        )
        v2.download_button(
            "Download issue samples (Excel)",
            data=dataframe_to_excel_bytes(issues_df, sheet_name="Validation Issues"),
            file_name=f"validation_issues_batch_{r['batch_id']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        st.success("No missing or invalid values were found in the configured checks for this batch.")


@run_fragment
def _render_reconciliation_explorer(key: str) -> None:
    statuses = ["All"] + cached_reconciliation_statuses(key)
    if len(statuses) <= 1:
        render_empty_state(
            "No reconciliation results yet",
            "Click 'Run invoice-to-shipping-bill reconciliation' above once normalized records exist.",
        )
        return

    c1, c2, c3, c4 = st.columns([2, 1, 1, 1])
    chosen_status = c1.selectbox("Filter status", statuses, key="rec_status_filter")
    page_size = c2.selectbox("Rows / page", [100, 250, 500, 1000], index=0, key="rec_page_size")
    total_rec = cached_reconciliation_count(key, chosen_status)
    total_pages = max(1, (total_rec + page_size - 1) // page_size)
    if "rec_page_num" in st.session_state:
        st.session_state["rec_page_num"] = clamp_page_number(st.session_state["rec_page_num"], total_pages)
    rec_page = c3.number_input("Page", min_value=1, max_value=total_pages, value=1, step=1, key="rec_page_num")
    raw_mode = c4.checkbox("Raw sortable numbers", value=False, key="rec_raw_numbers")

    st.caption(
        f"{format_indian_number(total_rec, 0)} active reconciliation record(s) · "
        f"Page {format_indian_number(rec_page, 0)} of {format_indian_number(total_pages, 0)}"
    )
    shown = pd.DataFrame(
        get_reconciliation_rows(chosen_status, limit=page_size, offset=(rec_page - 1) * page_size)
    )
    show_dataframe(shown, raw_numeric=raw_mode, use_container_width=True, hide_index=True, height=440)
    if not shown.empty:
        r1, r2 = st.columns([1, 1])
        r1.download_button(
            "Download page (CSV)",
            dataframe_to_safe_csv_bytes(shown),
            "invoice_shipping_reconciliation.csv",
            "text/csv",
            key="rec_dl_page_csv",
        )
        r2.download_button(
            "Download page (Excel)",
            dataframe_to_excel_bytes(shown, sheet_name="Reconciliation"),
            "invoice_shipping_reconciliation_page.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="rec_dl_page_xlsx",
        )
        render_recon_custom_export_panel(
            key=key,
            chosen_status=chosen_status,
            total_rec=total_rec,
            get_rows_fn=lambda lim: pd.DataFrame(get_reconciliation_rows(chosen_status, limit=lim, offset=0)),
        )


def _render_reconciliation_tab(key: str, batches: pd.DataFrame, norm_stats: dict) -> None:
    render_section_header(
        "Normalized data & invoice ↔ shipping-bill reconciliation",
        "Exact normalized invoice-number matching; one invoice can link to multiple shipping bills. Reviewed manual links are preserved.",
    )
    supported = batches[
        (batches["status"] != "VOIDED") & batches["source_type"].isin(["SAP Export Sales", "EDIS Shipping Bills"])
    ] if not batches.empty else pd.DataFrame()

    b1, b2 = st.columns(2)
    with b1:
        if supported.empty:
            st.caption("Import SAP Export Sales and EDIS Shipping Bills to enable normalization.")
        elif st.button("Normalize SAP Export Sales & EDIS batches", type="primary"):
            with st.spinner("Building normalized records…"):
                try:
                    st.session_state["normalization_results"] = normalize_all_supported_batches()
                    clear_data_management_caches()
                    st.rerun()
                except Exception as exc:
                    st.error(f"Normalization failed: {exc}")

    with b2:
        can_reconcile = norm_stats["invoice_count"] > 0 and norm_stats["shipping_count"] > 0
        if not can_reconcile:
            st.caption("Normalize at least one SAP Export Sales batch and one EDIS batch to reconcile.")
        elif st.button("Run invoice-to-shipping-bill reconciliation", type="primary"):
            with st.spinner("Running incremental reconciliation…"):
                try:
                    st.session_state["reconciliation_results"] = reconcile_all()
                    clear_data_management_caches()
                    st.rerun()
                except Exception as exc:
                    st.error(f"Reconciliation failed: {exc}")

    if st.session_state.get("normalization_results"):
        with st.expander("Latest normalization run results", expanded=False):
            render_html_table(pd.DataFrame(st.session_state["normalization_results"]))

    rec_results = st.session_state.get("reconciliation_results")
    if rec_results and rec_results.get("write_stats"):
        ws = rec_results["write_stats"]
        st.caption(
            f"Last incremental run: inserted {format_indian_number(ws['inserted'], 0)} · "
            f"updated {format_indian_number(ws['updated'], 0)} · "
            f"deleted {format_indian_number(ws['deleted'], 0)} · "
            f"unchanged {format_indian_number(ws['unchanged'], 0)} · "
            f"{ws['elapsed_ms']} ms"
        )

    overview = cached_reconciliation_overview(key)
    if overview:
        render_chart_header("Reconciliation status distribution", f"{format_indian_number(sum(overview.values()), 0)} active records")
        render_plotly(status_breakdown_chart(overview), key="rec_status_chart")

    _render_reconciliation_explorer(key)


def render_data_management() -> None:
    key = db_key()
    batches = cached_batches(key)
    norm_stats = cached_normalization_stats(key)
    active_rows = int(batches.loc[batches["status"] != "VOIDED", "row_count"].sum()) if not batches.empty else 0
    voided_count = int((batches["status"] == "VOIDED").sum()) if not batches.empty else 0

    badges = [("Offline SQLite", "navy"), (APP_VERSION, "teal")]
    if voided_count:
        badges.append((f"{voided_count} voided", "warning"))

    render_page_header(
        "Data Management",
        "Import source reports, audit batch history, run structural validation, and reconcile export invoices with shipping bills.",
        badges=badges,
    )

    render_kpi_grid(
        [
            {"label": "Imported batches", "value": format_indian_number(len(batches), 0), "accent": "navy"},
            {"label": "Active source rows", "value": format_indian_number(active_rows, 0), "accent": "teal"},
            {"label": "Normalized invoices", "value": format_indian_number(norm_stats["invoice_count"], 0), "accent": "navy"},
            {
                "label": "Shipping-bill rows",
                "value": format_indian_number(norm_stats["shipping_count"], 0),
                "sub": f"{format_indian_number(norm_stats['run_count'], 0)} normalization runs",
                "accent": "slate",
            },
        ],
        columns=4,
    )

    tab_import, tab_history, tab_validate, tab_reconcile = st.tabs(
        ["Import Centre", "Batch History", "Validation", "Normalization & Reconciliation"]
    )
    with tab_import:
        _render_import_tab()
    with tab_history:
        _render_history_tab(batches)
    with tab_validate:
        _render_validation_tab(batches)
    with tab_reconcile:
        _render_reconciliation_tab(key, batches, norm_stats)

    st.caption(
        "Scope note: IRM allocation workflows, e-BRC, and the full marine insurance register are subsequent stages. "
        "No invoice-level settlement is inferred from customer-level remittance totals."
    )
