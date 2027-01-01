"""Reusable, accessible, HTML-escaped UI components for Trade Intelligence."""
from __future__ import annotations

import html
import inspect
from typing import Iterable, Sequence

import pandas as pd

from ui.formatting import format_indian_number
from ui.theme import APP_VERSION, LOGO_SVG

_FINANCIAL_TOKENS = (
    "amount",
    "value",
    "price",
    "gst",
    "sum insured",
    "calculated si",
    "reconciliation difference",
)


def _esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def build_page_header_html(
    title: str,
    subtitle: str,
    badges: Sequence[tuple[str, str]] | None = None,
) -> str:
    badge_html = ""
    if badges:
        pills = "".join(
            f'<span class="ti-pill ti-pill-{_esc(tone)}">{_esc(label)}</span>'
            for label, tone in badges
        )
        badge_html = f'<div class="ti-badge-row">{pills}</div>'
    return (
        '<header class="ti-page-header">'
        f'<div><h1>{_esc(title)}</h1>'
        f'<p class="ti-page-sub">{_esc(subtitle)}</p></div>'
        f"{badge_html}"
        "</header>"
    )


def render_page_header(
    title: str,
    subtitle: str,
    badges: Sequence[tuple[str, str]] | None = None,
) -> None:
    import streamlit as st
    st.markdown(build_page_header_html(title, subtitle, badges), unsafe_allow_html=True)


def render_section_header(title: str, subtitle: str | None = None, level: int = 2) -> None:
    import streamlit as st
    tag = "h2" if level <= 2 else "h3"
    sub = f'<p class="ti-section-sub">{_esc(subtitle)}</p>' if subtitle else ""
    st.markdown(
        f'<div class="ti-section-head"><{tag}>{_esc(title)}</{tag}>{sub}</div>',
        unsafe_allow_html=True,
    )


def render_chart_header(title: str, meta: str | None = None) -> None:
    import streamlit as st
    meta_html = f'<span class="ti-chart-meta">{_esc(meta)}</span>' if meta else ""
    st.markdown(
        f'<div class="ti-chart-card-head"><h3 class="ti-chart-title">{_esc(title)}</h3>{meta_html}</div>',
        unsafe_allow_html=True,
    )


def build_kpi_grid_html(cards: Sequence[dict], columns: int = 4) -> str:
    """Build an accessible responsive CSS grid of KPI cards.

    Each card dict supports:
      label, value, sub (optional), accent ('navy'|'teal'|'success'|'warning'|'danger'|'slate'),
      delta (optional str), delta_dir ('up'|'down'|'flat')
    """
    cols = max(1, min(int(columns), 6))
    parts = [f'<div class="ti-kpi-grid" style="--ti-kpi-cols:{cols}">']
    for card in cards:
        accent = _esc(card.get("accent", "navy"))
        label = _esc(card.get("label", ""))
        value = _esc(card.get("value", ""))
        sub = card.get("sub")
        sub_html = f'<div class="ti-kpi-sub">{_esc(sub)}</div>' if sub else ""
        delta = card.get("delta")
        delta_html = ""
        if delta:
            direction = card.get("delta_dir", "flat")
            if direction not in ("up", "down", "flat"):
                direction = "flat"
            symbol = "▲ " if direction == "up" else ("▼ " if direction == "down" else "• ")
            delta_html = f'<div class="ti-kpi-delta {direction}">{symbol}{_esc(delta)}</div>'
        parts.append(
            f'<div class="ti-kpi-card" data-accent="{accent}">'
            f'<div class="ti-kpi-label">{label}</div>'
            f'<div class="ti-kpi-value">{value}</div>'
            f"{sub_html}{delta_html}"
            "</div>"
        )
    parts.append("</div>")
    return "".join(parts)


def render_kpi_grid(cards: Sequence[dict], columns: int = 4) -> None:
    import streamlit as st
    st.markdown(build_kpi_grid_html(cards, columns=columns), unsafe_allow_html=True)


def render_empty_state(title: str, description: str) -> None:
    import streamlit as st
    st.markdown(
        '<div class="ti-empty" role="status">'
        f'<p class="ti-empty-title">{_esc(title)}</p>'
        f'<p class="ti-empty-desc">{_esc(description)}</p>'
        "</div>",
        unsafe_allow_html=True,
    )


def render_filter_chips(chips: Sequence[str]) -> None:
    import streamlit as st
    if not chips:
        return
    html_chips = "".join(f'<span class="ti-chip">{_esc(c)}</span>' for c in chips)
    st.markdown(
        f'<div class="ti-chip-strip" aria-label="Active filters">{html_chips}</div>',
        unsafe_allow_html=True,
    )


def render_sidebar_brand(db_path: str | None = None, version: str = APP_VERSION) -> None:
    import streamlit as st
    st.sidebar.markdown(
        f'<div class="ti-brand">{LOGO_SVG}'
        '<div class="ti-brand-text">'
        '<span class="ti-brand-name">Trade Intelligence</span>'
        f'<span class="ti-brand-meta">Offline SQLite · {_esc(version)}</span>'
        "</div></div>",
        unsafe_allow_html=True,
    )


def render_sidebar_footer(db_path: str | None, mode_label: str | None = None) -> None:
    import streamlit as st
    path_text = _esc(db_path or "Not configured")
    badge = (
        f'<span class="ti-pill ti-pill-teal" style="margin-bottom:0.35rem">{_esc(mode_label)}</span><br/>'
        if mode_label
        else ""
    )
    st.sidebar.markdown(
        '<div class="ti-sb-footer">'
        "<strong>Shared / Local Database</strong>"
        f"{badge}"
        f'<span class="ti-sb-dbpath">{path_text}</span>'
        "</div>",
        unsafe_allow_html=True,
    )


def clamp_page_number(current: int | None, total_pages: int) -> int:
    """Keep pagination values within [1, max(1, total_pages)] after filter changes."""
    upper = max(1, int(total_pages))
    try:
        val = int(current) if current is not None else 1
    except (TypeError, ValueError):
        val = 1
    return max(1, min(val, upper))


def _is_financial_col(col_name: str) -> bool:
    low = str(col_name).lower()
    return any(tok in low for tok in _FINANCIAL_TOKENS)


def build_html_table(
    df: pd.DataFrame,
    numeric_cols: Iterable[str] | None = None,
    financial_cols: Iterable[str] | None = None,
    decimals_map: dict[str, int] | None = None,
    totals: dict[str, str] | None = None,
    caption: str | None = None,
    aria_label: str | None = None,
    empty_message: str = "No records to display.",
) -> str:
    """Build a crisp, accessible semantic HTML table with Indian grouping & tabular-nums."""
    if df is None or df.empty:
        return (
            '<div class="ti-empty" role="status">'
            f'<p class="ti-empty-desc">{_esc(empty_message)}</p>'
            "</div>"
        )

    columns = list(df.columns)
    detected_numeric = {
        c for c in columns if pd.api.types.is_numeric_dtype(df[c])
    }
    num_set = set(numeric_cols) if numeric_cols is not None else detected_numeric
    fin_set = set(financial_cols) if financial_cols is not None else {
        c for c in num_set if _is_financial_col(c)
    }
    dec_map = decimals_map or {}

    region_label = _esc(aria_label or caption or "Data summary table")
    parts = [f'<div class="ti-table-wrap" role="region" tabindex="0" aria-label="{region_label}">']
    if caption:
        parts.append(f'<table class="ti-table"><caption>{_esc(caption)}</caption>')
    else:
        parts.append('<table class="ti-table">')

    parts.append("<thead><tr>")
    for col in columns:
        cls = ' class="num"' if col in num_set else ""
        parts.append(f'<th scope="col"{cls}>{_esc(col)}</th>')
    parts.append("</tr></thead><tbody>")

    for row in df.itertuples(index=False, name=None):
        parts.append("<tr>")
        for col, val in zip(columns, row):
            if col in num_set:
                if val is None or pd.isna(val):
                    text = "—"
                elif col in dec_map:
                    text = format_indian_number(val, dec_map[col])
                elif col in fin_set:
                    text = format_indian_number(val, 2)
                else:
                    text = format_indian_number(val)
                parts.append(f'<td class="num">{_esc(text)}</td>')
            else:
                text = "—" if val is None or (isinstance(val, float) and pd.isna(val)) else str(val)
                parts.append(f"<td>{_esc(text)}</td>")
        parts.append("</tr>")
    parts.append("</tbody>")

    if totals:
        parts.append("<tfoot><tr>")
        for idx, col in enumerate(columns):
            cls = ' class="num"' if col in num_set else ""
            if col in totals:
                cell = _esc(totals[col])
            elif idx == 0:
                cell = "Total"
            else:
                cell = ""
            parts.append(f"<td{cls}>{cell}</td>")
        parts.append("</tr></tfoot>")

    parts.append("</table></div>")
    return "".join(parts)


def render_html_table(df: pd.DataFrame, **kwargs) -> None:
    import streamlit as st
    st.markdown(build_html_table(df, **kwargs), unsafe_allow_html=True)


def stretch_kwargs(widget_fn, legacy_flag: bool = True) -> dict:
    """Use `width='stretch'` on newer Streamlit and `use_container_width=True` on older versions."""
    try:
        params = inspect.signature(widget_fn).parameters
        if "width" in params:
            return {"width": "stretch"}
    except (TypeError, ValueError):
        pass
    return {"use_container_width": legacy_flag}


PLOTLY_CONFIG = {
    "displayModeBar": "hover",
    "displaylogo": False,
    "responsive": True,
    "modeBarButtonsToRemove": [
        "select2d",
        "lasso2d",
        "autoScale2d",
        "toggleSpikelines",
        "hoverClosestCartesian",
        "hoverCompareCartesian",
    ],
}


def render_plotly(fig, key: str | None = None) -> None:
    import streamlit as st
    kwargs = stretch_kwargs(st.plotly_chart)
    if key is not None:
        kwargs["key"] = key
    st.plotly_chart(fig, config=PLOTLY_CONFIG, **kwargs)


def run_fragment(fn):
    """Wrap a function with `st.fragment` when available (Streamlit >= 1.37)."""
    try:
        import streamlit as st
    except ImportError:
        return fn
    frag = getattr(st, "fragment", None)
    if callable(frag):
        return frag(fn)
    return fn
