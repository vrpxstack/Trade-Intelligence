"""Trade Intelligence — lightweight, offline-first Streamlit entrypoint."""
from __future__ import annotations

from pathlib import Path
import streamlit as st

import config
from core.database import initialise_database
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
        "Choose a local or secured folder outside the application repository to store your SQLite database.",
        badges=[("Offline-first", "navy"), (APP_VERSION, "teal")],
    )
    default_folder = str(Path.home() / "Documents" / "Trade Intelligence Database")
    database_folder = st.text_input(
        "Database folder",
        value=default_folder,
        help="Your SQLite database and private cleaner profile stay outside the public repository folder.",
    )
    if st.button("Create database in this folder", type="primary"):
        try:
            db_path = config.set_database_location(database_folder)
            st.success(f"Database location saved: {db_path}")
            st.rerun()
        except Exception as exc:
            st.error(f"Could not use this folder: {exc}")
    st.stop()


@st.cache_resource(show_spinner=False)
def _ensure_database_ready(db_path_str: str) -> bool:
    initialise_database()
    return True


_ensure_database_ready(str(config.DATABASE_PATH))

render_sidebar_brand(str(config.DATABASE_PATH), APP_VERSION)

WORKSPACES = (
    "Data Management",
    "Sales Data Explorer",
    "Transit Insurance",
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
elif page == "Database Diagnostics":
    from ui.db_diagnostics import render_db_diagnostics
    render_db_diagnostics()
else:
    from ui.data_management import render_data_management
    render_data_management()

render_sidebar_footer(str(config.DATABASE_PATH))
