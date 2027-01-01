"""Read-only SQL Query Explorer workspace with templates, schema browser, and Excel/CSV export."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core.database import is_shared_hana_db
from core.excel_export_service import dataframe_to_excel_bytes
from core.parsing_utils import dataframe_to_safe_csv_bytes
from core.sql_explorer_service import execute_readonly_query, get_starter_templates
from ui.cache import cached_db_schema, db_key
from ui.components import render_empty_state, render_kpi_grid, render_page_header, render_section_header
from ui.formatting import format_indian_number, show_dataframe


def render_sql_explorer() -> None:
    key = db_key()
    shared_mode = is_shared_hana_db()

    render_page_header(
        "SQL Query Explorer",
        "Run read-only SQLite SELECT queries directly in your browser (no Jupyter or Python needed) and export results to Excel or CSV.",
        badges=[
            ("Read-Only URI (mode=ro)", "teal"),
            ("Shared HANA DB" if shared_mode else "Standalone DB", "navy"),
        ],
    )

    templates = get_starter_templates(shared_mode=shared_mode)
    default_sql = next(iter(templates.values()))
    if "sql_editor_text" not in st.session_state:
        st.session_state["sql_editor_text"] = default_sql

    editor_col, schema_col = st.columns([2.15, 1])

    with editor_col:
        render_section_header("Query editor", "Only single read-only SELECT, WITH, EXPLAIN, or PRAGMA queries are allowed.")
        t1, t2 = st.columns([2.2, 1])
        chosen_template = t1.selectbox("Starter template", list(templates.keys()), key="sql_template_pick")
        if t2.button("Load template", type="secondary"):
            st.session_state["sql_editor_text"] = templates[chosen_template]
            st.rerun()

        sql_text = st.text_area(
            "SQL query",
            height=220,
            key="sql_editor_text",
            label_visibility="collapsed",
        )
        c1, c2, c3 = st.columns([1.2, 1, 1])
        max_rows = c1.selectbox(
            "Max rows",
            [1000, 5000, 25000, 100000],
            index=1,
            format_func=lambda n: format_indian_number(n, 0),
            key="sql_max_rows",
        )
        run_clicked = c2.button("Run SQL query", type="primary")
        raw_mode = c3.checkbox("Raw sortable numbers", value=False, key="sql_raw_numbers")

        if run_clicked:
            with st.spinner("Running read-only query…"):
                try:
                    result = execute_readonly_query(sql_text, max_rows=max_rows)
                    st.session_state["sql_last_result"] = result
                    st.session_state.pop("sql_last_error", None)
                except Exception as exc:
                    st.session_state["sql_last_error"] = str(exc)
                    st.session_state.pop("sql_last_result", None)

    with schema_col:
        render_section_header("Schema browser", "Tables & views in active DB")
        schema_search = st.text_input("Filter tables", placeholder="e.g. sales, recon, invoice", key="sql_schema_filter")
        objects = cached_db_schema(key)
        filtered_objs = [
            o for o in objects if not schema_search.strip() or schema_search.strip().casefold() in o["name"].casefold()
        ]
        if not filtered_objs:
            st.caption("No matching tables or views.")
        else:
            with st.container(height=320):
                for obj in filtered_objs:
                    icon_tag = "VIEW" if obj["type"] == "view" else "TABLE"
                    with st.expander(f"{obj['name']}  ·  {icon_tag} ({len(obj['columns'])})", expanded=False):
                        col_lines = "\n".join(f"{c['name']}  ({c['type']})" for c in obj["columns"])
                        st.code(col_lines, language="text")

    if st.session_state.get("sql_last_error"):
        st.error(f"Query rejected or failed: {st.session_state['sql_last_error']}")

    result = st.session_state.get("sql_last_result")
    if result is not None:
        df: pd.DataFrame = result["df"]
        render_kpi_grid(
            [
                {"label": "Rows returned", "value": format_indian_number(result["row_count"], 0), "accent": "navy"},
                {"label": "Columns", "value": format_indian_number(len(df.columns), 0), "accent": "teal"},
                {"label": "Execution time", "value": f"{result['elapsed_ms']:.1f} ms", "accent": "slate"},
                {
                    "label": "Limit status",
                    "value": "Truncated" if result["truncated"] else "Complete",
                    "accent": "warning" if result["truncated"] else "success",
                },
            ],
            columns=4,
        )
        if result["truncated"]:
            st.warning(
                f"Output stopped at the selected limit ({format_indian_number(max_rows, 0)} rows). "
                "Add a WHERE filter or increase Max rows before exporting."
            )
        if df.empty:
            render_empty_state("Query returned 0 rows", "Adjust your WHERE clause and run again.")
        else:
            preview_df = df.head(2000)
            if len(df) > 2000:
                st.caption(
                    f"Showing first 2,000 rows in browser for speed. Downloads include all "
                    f"{format_indian_number(len(df), 0)} returned rows."
                )
            show_dataframe(preview_df, raw_numeric=raw_mode, use_container_width=True, hide_index=True, height=420)
            d1, d2 = st.columns([1, 1])
            d1.download_button(
                f"Download result (Excel · {format_indian_number(len(df), 0)} rows)",
                dataframe_to_excel_bytes(df, sheet_name="Query Result"),
                "trade_intelligence_query.xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="sql_dl_xlsx",
            )
            d2.download_button(
                f"Download result (CSV · {format_indian_number(len(df), 0)} rows)",
                dataframe_to_safe_csv_bytes(df),
                "trade_intelligence_query.csv",
                "text/csv",
                key="sql_dl_csv",
            )

    with st.expander("Optional: Connect externally from Jupyter Notebook or Python", expanded=False):
        st.caption(
            "Trade Intelligence itself does not use Jupyter Notebook — it queries SQLite directly via Python's "
            "built-in `sqlite3`. If analysts want to script in Jupyter externally, open the same `.sqlite3` file read-only:"
        )
        st.code(
            'import sqlite3, pandas as pd\n'
            'from pathlib import Path\n'
            'uri = Path(r"D:\\path\\to\\shared.sqlite3").as_uri() + "?mode=ro"\n'
            'with sqlite3.connect(uri, uri=True) as conn:\n'
            '    df = pd.read_sql_query("SELECT * FROM v_sales_facts_active LIMIT 100", conn)',
            language="python",
        )
