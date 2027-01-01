"""Trade Intelligence — lightweight, offline-first Streamlit entrypoint."""
from __future__ import annotations

from pathlib import Path
import streamlit as st

import config
from core.database import initialise_database, is_shared_hana_db
from ui.components import render_page_header, render_sidebar_brand, render_sidebar_footer
from ui.theme import APP_VERSION, inject_theme

st.set_page_config(
    page_title="Trade Intelligence",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_theme()

if config.DATABASE_PATH is None:
    render_page_header(
        "Trade Intelligence — First-Time Setup",
        "Point to your shared SAP-Daily-Sales-Automation SQLite file (.sqlite3 / .db) or choose a local folder outside both repositories.",
        badges=[("Offline-first", "navy"), (APP_VERSION, "teal")],
    )
    default_folder = str(Path.home() / "Documents" / "Trade Intelligence Database")
    database_location = st.text_input(
        "Shared SQLite file path or database folder",
        value=default_folder,
        help="Enter an exact .sqlite3/.db path to share with SAP-Daily-Sales-Automation, or a local folder to create export_intelligence.db. Keep it on a local SSD (not OneDrive or a network share).",
    )
    if st.button("Save database location", type="primary"):
        try:
            db_path = config.set_database_location(database_location)
            st.success(f"Database location saved: {db_path}")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not use this location: {exc}")
    st.stop()


@st.cache_resource(show_spinner=False)
def _ensure_database_ready(db_path_str: str) -> bool:
    initialise_database()
    return True


_ensure_database_ready(str(config.DATABASE_PATH))
_shared_mode = is_shared_hana_db()

render_sidebar_brand(str(config.DATABASE_PATH), APP_VERSION)

WORKSPACES = (
    "Data Management",
    "Sales Data Explorer",
    "Transit Insurance",
    "SQL Query Explorer",
    "Database Diagnostics",
)

page = st.sidebar.radio(
    "Workspace",
    WORKSPACES,
    index=0,
    key="active_workspace",
)

# Lazy-import only the selected workspace so startup stays light and fast.
if page == "Sales Data Explorer":
    from ui.sales_explorer import render_sales_explorer
    render_sales_explorer()
elif page == "Transit Insurance":
    from ui.transit_insurance import render_transit_insurance
    render_transit_insurance()
elif page == "SQL Query Explorer":
    from ui.sql_explorer import render_sql_explorer
    render_sql_explorer()
elif page == "Database Diagnostics":
    from ui.db_diagnostics import render_db_diagnostics
    render_db_diagnostics()
else:
    from ui.data_management import render_data_management
    render_data_management()

render_sidebar_footer(
    str(config.DATABASE_PATH),
    mode_label="Shared HANA DB (RO analytics)" if _shared_mode else "Standalone DB",
)
