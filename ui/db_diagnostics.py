"""Database Diagnostics & Maintenance workspace — cached audit with storage chart."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.db_maintenance_service import (
    checkpoint_wal,
    compact_database,
    create_online_backup,
    measure_query_plans,
    record_diagnostics_snapshot,
    run_integrity_and_fk_check,
)
from ui.cache import cached_db_diagnostics, clear_all_data_caches, clear_diagnostics_cache, db_key
from ui.charts import storage_audit_chart
from ui.components import (
    render_chart_header,
    render_html_table,
    render_kpi_grid,
    render_page_header,
    render_plotly,
    render_section_header,
)
from ui.formatting import format_indian_number, show_dataframe
from ui.theme import APP_VERSION


def _mb(num_bytes: int | None) -> str:
    if num_bytes is None:
        return "N/A"
    return f"{num_bytes / (1024 * 1024):,.2f} MB"


def render_db_diagnostics() -> None:
    key = db_key()
    render_page_header(
        "Database Diagnostics",
        "Cached read-only storage & payload audit plus safe WAL checkpoint, integrity check, online backup, and VACUUM.",
        badges=[("DB-002 to DB-006", "navy"), (APP_VERSION, "teal")],
    )

    diag = cached_db_diagnostics(key)
    render_kpi_grid(
        [
            {"label": "Main DB size", "value": _mb(diag["db_bytes"]), "accent": "navy"},
            {"label": "WAL size", "value": _mb(diag["wal_bytes"]), "accent": "teal"},
            {
                "label": "Reclaimable pages",
                "value": _mb(diag["reclaimable_bytes"]),
                "accent": "warning" if diag["reclaimable_bytes"] > 50 * 1024 * 1024 else "slate",
            },
            {"label": "Free disk space", "value": _mb(diag["free_disk_bytes"]), "accent": "success"},
        ],
        columns=4,
    )
    meta_col, btn_col = st.columns([4.5, 1])
    meta_col.caption(
        f"Path: `{diag['database_path']}` · Journal: `{diag['journal_mode']}` · "
        f"Page size: {format_indian_number(diag['page_size'], 0)} B · "
        f"Indexes: {format_indian_number(diag['index_count'], 0)} · Captured: {diag['captured_at']}"
    )
    if btn_col.button("Refresh diagnostics", type="secondary"):
        clear_diagnostics_cache()
        st.rerun()

    tab_storage, tab_maint, tab_plans = st.tabs(
        ["Storage & Payload Audit", "Maintenance Actions", "Query Plans & Indexes"]
    )

    with tab_storage:
        render_chart_header("Physical table size vs JSON payload (MB)", "Sorted by largest footprint")
        render_plotly(storage_audit_chart(diag["tables"]), key="diag_storage_chart")

        table_rows = [
            {
                "Table": t["table"],
                "Role": t["role"],
                "Rows": t["rows"],
                "Payload Column": t["payload_column"] or "—",
                "Payload (MB)": round(t["payload_bytes"] / (1024 * 1024), 2),
                "dbstat (MB)": round(t["dbstat_bytes"] / (1024 * 1024), 2) if t["dbstat_bytes"] is not None else None,
            }
            for t in diag["tables"]
        ]
        render_html_table(
            pd.DataFrame(table_rows),
            numeric_cols=("Rows", "Payload (MB)", "dbstat (MB)"),
            decimals_map={"Rows": 0, "Payload (MB)": 2, "dbstat (MB)": 2},
        )
        if st.button("Record baseline snapshot to private DB folder"):
            path = record_diagnostics_snapshot(diag)
            st.success(f"Snapshot appended to `{path}`.")

    with tab_maint:
        render_section_header("Safe maintenance operations", "Online backups are created before compaction.")
        m1, m2, m3, m4 = st.columns(4)
        if m1.button("Integrity & FK check"):
            res = run_integrity_and_fk_check()
            if res["ok"]:
                st.success("PRAGMA integrity_check: ok · 0 foreign-key errors.")
            else:
                st.error(f"Integrity issues: {res['integrity']} · FK errors: {len(res['foreign_key_errors'])}")
                if res["foreign_key_errors"]:
                    show_dataframe(pd.DataFrame(res["foreign_key_errors"]), use_container_width=True, hide_index=True)

        if m2.button("Checkpoint WAL"):
            try:
                res = checkpoint_wal("TRUNCATE")
                clear_diagnostics_cache()
                st.success(
                    f"WAL checkpoint complete (busy={res['busy']}, log={res['log_frames']}, "
                    f"checkpointed={res['checkpointed_frames']})."
                )
            except Exception as exc:
                st.error(f"WAL checkpoint failed: {exc}")

        if m3.button("Create online backup"):
            try:
                path = create_online_backup("manual")
                st.success(f"Backup created: `{path}`.")
            except Exception as exc:
                st.error(f"Backup failed: {exc}")

        if m4.button("Backup & compact (VACUUM)", type="primary"):
            with st.spinner("Creating online backup and compacting database…"):
                try:
                    res = compact_database()
                    clear_all_data_caches()
                    st.success(
                        f"Compacted in {res['elapsed_ms']} ms: {_mb(res['before_bytes'])} → {_mb(res['after_bytes'])} "
                        f"(saved {_mb(res['saved_bytes'])}). Backup: `{res['backup_path']}`."
                    )
                except Exception as exc:
                    st.error(f"Compaction failed: {exc}")

    with tab_plans:
        render_section_header("Query plans & execution timings")
        if st.button("Measure core query plans", type="primary"):
            plans = measure_query_plans()
            rows = [
                {
                    "Query": p["query"],
                    "Elapsed (ms)": p["elapsed_ms"],
                    "Plan": " | ".join(p["plan"]) if p["plan"] else (p["error"] or ""),
                }
                for p in plans
            ]
            render_html_table(
                pd.DataFrame(rows),
                numeric_cols=("Elapsed (ms)",),
                decimals_map={"Elapsed (ms)": 2},
            )
        with st.expander(f"Index inventory ({format_indian_number(diag['index_count'], 0)})", expanded=False):
            show_dataframe(pd.DataFrame(diag["indexes"]), use_container_width=True, hide_index=True)
