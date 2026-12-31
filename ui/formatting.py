"""Indian numbering-system presentation helpers (display only; never alter stored values)."""
from __future__ import annotations

import math
import pandas as pd

from ui.theme import PALETTE

_FINANCIAL_TOKENS = (
    "amount",
    "value",
    "price",
    "gst",
    "sum insured",
    "calculated si",
    "reconciliation difference",
)


def format_indian_number(value, decimals: int | None = None) -> str:
    if value is None or pd.isna(value):
        return ""
    number = float(value)
    if not math.isfinite(number):
        return str(value)
    if decimals is None:
        decimals = 2 if not number.is_integer() else 0
    sign = "-" if number < 0 else ""
    number = abs(number)
    whole = int(number)
    fraction = f"{number:.{decimals}f}".split(".")[1] if decimals else ""
    digits = str(whole)
    if len(digits) > 3:
        last_three, rest = digits[-3:], digits[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        digits = ",".join(groups + [last_three])
    return f"{sign}{digits}" + (f".{fraction}" if decimals else "")


def format_indian_compact(value, decimals: int = 2) -> str:
    """Express a value in lakh/crore units for compact KPI and axis labels."""
    n = float(value or 0)
    if not math.isfinite(n):
        return str(value)
    absolute = abs(n)
    if absolute >= 10_000_000:
        return f"{n / 10_000_000:.{decimals}f} Cr"
    if absolute >= 100_000:
        return f"{n / 100_000:.{decimals}f} Lakh"
    return format_indian_number(n, decimals=decimals)


def format_indian_axis_tick(value) -> str:
    """Compact Indian tick label without unnecessary trailing `.00` clutter."""
    n = float(value or 0)
    if not math.isfinite(n):
        return ""
    if n == 0:
        return "0"
    absolute = abs(n)
    if absolute >= 10_000_000:
        scaled = n / 10_000_000
        return f"{scaled:.2f}".rstrip("0").rstrip(".") + " Cr"
    if absolute >= 100_000:
        scaled = n / 100_000
        return f"{scaled:.2f}".rstrip("0").rstrip(".") + " L"
    return format_indian_number(n, decimals=0)


def format_dataframe_indian(df: pd.DataFrame) -> pd.DataFrame:
    """Return a display copy with Indian-formatted numeric columns (no pandas Styler overhead)."""
    if df is None or df.empty:
        return df
    display = df.copy()
    for column in display.columns:
        series = display[column]
        if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
            column_name = str(column).lower()
            financial = any(token in column_name for token in _FINANCIAL_TOKENS)
            decimals = 2 if financial else None
            display[column] = [
                format_indian_number(v, decimals) if (v is not None and not pd.isna(v)) else ""
                for v in series.tolist()
            ]
    return display


def show_dataframe(df: pd.DataFrame, *, raw_numeric: bool = False, **kwargs):
    """Render numeric DataFrame cells with Indian comma grouping via fast Arrow serialization.

    Replaces the slow pandas `Styler.format()` path so large tables load smoothly
    in the browser without losing Indian comma grouping.
    """
    import inspect
    import streamlit as st

    call_kwargs = dict(kwargs)
    if "use_container_width" in call_kwargs:
        try:
            if "width" in inspect.signature(st.dataframe).parameters:
                use_full = call_kwargs.pop("use_container_width")
                call_kwargs.setdefault("width", "stretch" if use_full else "content")
        except (TypeError, ValueError):
            pass

    if df is None or df.empty or raw_numeric:
        return st.dataframe(df, **call_kwargs)
    return st.dataframe(format_dataframe_indian(df), **call_kwargs)


def indian_plotly_chart(df: pd.DataFrame, x_column: str, y_column: str, chart_type="bar", height=360):
    """Modernized Plotly chart preserving Indian-grouped numeric ticks and hover customdata."""
    import plotly.graph_objects as go

    vals = [float(v or 0) for v in df[y_column].tolist()]
    labels = [str(v) for v in df[x_column].tolist()]
    formatted = [format_indian_number(v, 2) for v in vals]
    compact_labels = [format_indian_axis_tick(v) for v in vals]
    fig = go.Figure()

    if chart_type == "line":
        fig.add_trace(
            go.Scatter(
                x=labels,
                y=vals,
                mode="lines+markers",
                line=dict(color=PALETTE["navy"], width=2.5, shape="spline", smoothing=0.35),
                marker=dict(
                    size=7,
                    color=PALETTE["surface"],
                    line=dict(color=PALETTE["teal"], width=2.2),
                ),
                fill="tozeroy",
                fillcolor="rgba(14, 165, 164, 0.12)",
                customdata=formatted,
                hovertemplate="Value: <b>%{customdata}</b><extra></extra>",
            )
        )
    else:
        fig.add_trace(
            go.Bar(
                x=labels,
                y=vals,
                marker=dict(
                    color=PALETTE["navy"],
                    line=dict(width=0),
                    cornerradius=6,
                ),
                text=compact_labels,
                textposition="outside",
                textfont=dict(size=11, color=PALETTE["muted"]),
                cliponaxis=False,
                customdata=formatted,
                hovertemplate="Value: <b>%{customdata}</b><extra></extra>",
            )
        )

    if vals:
        lo, hi = min(0, min(vals)), max(vals)
        if lo == 0 and hi == 0:
            ticks = [0]
        else:
            span = hi - lo
            ticks = [lo + span * i / 5 for i in range(6)]
        fig.update_yaxes(
            tickmode="array",
            tickvals=ticks,
            ticktext=[format_indian_number(v, 0) for v in ticks],
            gridcolor="#E2E8F0",
            griddash="dot",
            zerolinecolor=PALETTE["border_strong"],
            showline=False,
            tickfont=dict(size=11, color=PALETTE["muted"]),
        )
    else:
        fig.update_yaxes(gridcolor="#E2E8F0", griddash="dot", showline=False)

    fig.update_xaxes(
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11, color=PALETTE["ink_secondary"]),
    )
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=14, t=24, b=10),
        showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Segoe UI, system-ui, sans-serif", color=PALETTE["ink"]),
        hovermode="x unified",
        hoverlabel=dict(
            bgcolor=PALETTE["navy_dark"],
            bordercolor=PALETTE["navy_dark"],
            font=dict(color="#FFFFFF", size=12, family="Segoe UI, system-ui, sans-serif"),
        ),
        bargap=0.32,
    )
    return fig
