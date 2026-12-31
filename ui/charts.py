"""Modern, lightweight, offline Plotly chart builders with Indian numbering."""
from __future__ import annotations

import math
from typing import Mapping, Sequence

import pandas as pd

from ui.formatting import format_indian_axis_tick, format_indian_number
from ui.theme import PALETTE

_FONT = "Segoe UI, system-ui, -apple-system, sans-serif"

_STATUS_COLORS = {
    "MATCHED": PALETTE["success_bar"],
    "VALUE_MISMATCH": PALETTE["warning_bar"],
    "CURRENCY_MISMATCH": "#B45309",
    "MULTIPLE_POSSIBLE_MATCHES": "#0284C7",
    "REQUIRES_MANUAL_REVIEW": "#D97706",
    "UNMATCHED_INVOICE": PALETTE["slate"],
    "UNMATCHED_SHIPPING_BILL": PALETTE["danger_bar"],
}


def _nice_ticks(values: Sequence[float], target_count: int = 5) -> tuple[list[float], list[str], float, float]:
    """Compute clean round axis ticks formatted with compact Indian units."""
    clean = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not clean:
        return [0.0], ["0"], 0.0, 1.0
    lo = min(0.0, min(clean))
    hi = max(0.0, max(clean))
    if lo == 0.0 and hi == 0.0:
        return [0.0], ["0"], 0.0, 1.0
    span = hi - lo
    raw_step = span / max(1, target_count)
    magnitude = 10 ** math.floor(math.log10(raw_step))
    norm = raw_step / magnitude
    if norm <= 1:
        step = 1 * magnitude
    elif norm <= 2:
        step = 2 * magnitude
    elif norm <= 2.5:
        step = 2.5 * magnitude
    elif norm <= 5:
        step = 5 * magnitude
    else:
        step = 10 * magnitude

    tick_lo = math.floor(lo / step) * step
    tick_hi = math.ceil(hi / step) * step
    ticks = []
    cur = tick_lo
    while cur <= tick_hi + step * 0.01:
        ticks.append(0.0 if abs(cur) < 1e-9 else cur)
        cur += step
    labels = [format_indian_axis_tick(t) for t in ticks]
    return ticks, labels, tick_lo, tick_hi


def _truncate(text: str, max_len: int) -> str:
    clean = str(text or "").strip() or "(Blank)"
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _apply_base_layout(fig, height: int, *, hovermode: str = "x unified", legend: bool = False, margin=None):
    fig.update_layout(
        height=height,
        margin=margin or dict(l=12, r=16, t=28 if legend else 18, b=16),
        showlegend=legend,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=_FONT, color=PALETTE["ink"], size=12),
        hovermode=hovermode,
        hoverlabel=dict(
            bgcolor=PALETTE["navy_dark"],
            bordercolor=PALETTE["navy_dark"],
            font=dict(color="#FFFFFF", size=12, family=_FONT),
        ),
    )
    if legend:
        fig.update_layout(
            legend=dict(
                orientation="h",
                yanchor="bottom",
                y=1.02,
                xanchor="left",
                x=0,
                font=dict(size=11.5, color=PALETTE["ink_secondary"]),
                bgcolor="rgba(0,0,0,0)",
            )
        )
    return fig


def monthly_trend_chart(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    invoices_col: str | None = None,
    value_label: str = "Sales value",
    height: int = 330,
    show_average: bool = True,
):
    """Smooth spline area trend with compact Indian axis ticks, average reference, and exact hover."""
    import plotly.graph_objects as go

    if df is None or df.empty:
        return _apply_base_layout(go.Figure(), height)

    x_vals = [str(v) for v in df[x_col].tolist()]
    y_vals = [float(v or 0) for v in df[y_col].tolist()]
    inv_vals = [int(v or 0) for v in df[invoices_col].tolist()] if (invoices_col and invoices_col in df.columns) else None

    if inv_vals is not None:
        customdata = [[format_indian_number(y, 2), format_indian_number(inv, 0)] for y, inv in zip(y_vals, inv_vals)]
        hovertemplate = (
            f"{value_label}: <b>%{{customdata[0]}}</b><br>"
            "Invoices: %{customdata[1]}<extra></extra>"
        )
    else:
        customdata = [format_indian_number(y, 2) for y in y_vals]
        hovertemplate = f"{value_label}: <b>%{{customdata}}</b><extra></extra>"

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=x_vals,
            y=y_vals,
            mode="lines+markers",
            name=value_label,
            line=dict(color=PALETTE["navy"], width=2.5, shape="spline", smoothing=0.35),
            marker=dict(
                size=7,
                color=PALETTE["surface"],
                line=dict(color=PALETTE["teal"], width=2.2),
            ),
            fill="tozeroy",
            fillcolor="rgba(14, 165, 164, 0.11)",
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )

    if show_average and len(y_vals) >= 2:
        avg = sum(y_vals) / len(y_vals)
        fig.add_hline(
            y=avg,
            line_dash="dash",
            line_width=1.25,
            line_color=PALETTE["slate"],
            annotation_text=f"Avg {format_indian_axis_tick(avg)}",
            annotation_position="top right",
            annotation_font=dict(size=10.5, color=PALETTE["muted"], family=_FONT),
        )

    ticks, tick_labels, tick_lo, tick_hi = _nice_ticks(y_vals)
    y_lo = tick_lo * 1.08 if tick_lo < 0 else min(0.0, tick_lo)
    y_hi = tick_hi * 1.08 if tick_hi > 0 else (1.0 if y_lo == 0 else 0.0)
    fig.update_yaxes(
        tickmode="array",
        tickvals=ticks,
        ticktext=tick_labels,
        range=[y_lo, y_hi],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor=PALETTE["border_strong"],
        zerolinewidth=1,
        showline=False,
        tickfont=dict(size=11, color=PALETTE["muted"]),
    )
    fig.update_xaxes(
        type="category",
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11, color=PALETTE["ink_secondary"]),
        tickangle=-30 if len(x_vals) > 9 else 0,
    )
    return _apply_base_layout(fig, height, hovermode="x unified", legend=False, margin=dict(l=8, r=18, t=22, b=16))


def horizontal_ranked_bar_chart(
    df: pd.DataFrame,
    label_col: str,
    value_col: str,
    invoices_col: str | None = None,
    color: str | None = None,
    height: int | None = None,
    max_label_len: int = 28,
):
    """Ranked horizontal bars with readable labels, share %, and exact Indian hover values."""
    import plotly.graph_objects as go

    if df is None or df.empty:
        return _apply_base_layout(go.Figure(), height or 230)

    work = df.copy()
    raw_labels = [str(v) for v in work[label_col].tolist()]
    short_labels = [_truncate(lbl, max_label_len) for lbl in raw_labels]
    # Disambiguate truncated labels that collide so Plotly keeps each bar separate.
    seen: dict[str, int] = {}
    unique_labels = []
    for lbl in short_labels:
        count = seen.get(lbl, 0)
        seen[lbl] = count + 1
        unique_labels.append(lbl if count == 0 else f"{lbl} ({count + 1})")

    vals = [float(v or 0) for v in work[value_col].tolist()]
    total = sum(v for v in vals if v > 0) or 0.0
    shares = [(v / total * 100.0) if total > 0 else 0.0 for v in vals]
    inv_vals = [int(v or 0) for v in work[invoices_col].tolist()] if (invoices_col and invoices_col in work.columns) else None

    bar_texts = [
        f"{format_indian_axis_tick(v)} · {s:.1f}%" if total > 0 else format_indian_axis_tick(v)
        for v, s in zip(vals, shares)
    ]
    customdata = [
        [
            raw,
            format_indian_number(v, 2),
            f"{s:.1f}%",
            format_indian_number(inv_vals[i], 0) if inv_vals is not None else "",
        ]
        for i, (raw, v, s) in enumerate(zip(raw_labels, vals, shares))
    ]
    hovertemplate = (
        "<b>%{customdata[0]}</b><br>"
        "Value: %{customdata[1]} (%{customdata[2]})"
        + ("<br>Invoices: %{customdata[3]}" if inv_vals is not None else "")
        + "<extra></extra>"
    )

    bar_color = color or PALETTE["navy"]
    fig = go.Figure(
        go.Bar(
            x=vals,
            y=unique_labels,
            orientation="h",
            marker=dict(color=bar_color, cornerradius=6, line=dict(width=0)),
            text=bar_texts,
            textposition="outside",
            textfont=dict(size=11, color=PALETTE["ink_secondary"]),
            cliponaxis=False,
            customdata=customdata,
            hovertemplate=hovertemplate,
        )
    )

    ticks, tick_labels, tick_lo, tick_hi = _nice_ticks(vals, target_count=4)
    x_max = max(max(vals, default=0.0), tick_hi) * 1.28 if max(vals, default=0.0) > 0 else 1.0
    fig.update_xaxes(
        tickmode="array",
        tickvals=ticks,
        ticktext=tick_labels,
        range=[min(0.0, tick_lo), x_max],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor=PALETTE["border_strong"],
        showline=False,
        tickfont=dict(size=10.5, color=PALETTE["muted"]),
    )
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11.5, color=PALETTE["ink"]),
        automargin=True,
    )
    chart_height = height or max(230, min(520, 40 * len(vals) + 64))
    return _apply_base_layout(fig, chart_height, hovermode="closest", legend=False, margin=dict(l=8, r=24, t=12, b=24))


def period_comparison_chart(
    current_label: str,
    current_val: float,
    previous_label: str,
    previous_val: float,
    value_label: str = "Sales value",
    height: int = 250,
):
    """Side-by-side comparison bars for MoM or YoY analysis."""
    import plotly.graph_objects as go

    labels = [f"Previous ({previous_label})", f"Selected ({current_label})"]
    vals = [float(previous_val or 0), float(current_val or 0)]
    colors = ["#94A3B8", PALETTE["navy"]]

    fig = go.Figure(
        go.Bar(
            x=labels,
            y=vals,
            marker=dict(color=colors, cornerradius=6, line=dict(width=0)),
            text=[format_indian_axis_tick(v) for v in vals],
            textposition="outside",
            textfont=dict(size=11.5, color=PALETTE["ink_secondary"]),
            cliponaxis=False,
            customdata=[format_indian_number(v, 2) for v in vals],
            hovertemplate=f"<b>%{{x}}</b><br>{value_label}: %{{customdata}}<extra></extra>",
            width=0.46,
        )
    )
    ticks, tick_labels, tick_lo, tick_hi = _nice_ticks(vals, target_count=4)
    fig.update_yaxes(
        tickmode="array",
        tickvals=ticks,
        ticktext=tick_labels,
        range=[min(0.0, tick_lo), tick_hi * 1.18 if tick_hi > 0 else 1.0],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor=PALETTE["border_strong"],
        showline=False,
        tickfont=dict(size=11, color=PALETTE["muted"]),
    )
    fig.update_xaxes(showgrid=False, linecolor=PALETTE["border"], tickfont=dict(size=11.5, color=PALETTE["ink"]))
    return _apply_base_layout(fig, height, hovermode="closest", legend=False, margin=dict(l=8, r=14, t=20, b=10))


def transit_monthly_chart(
    series_by_category: Mapping[str, pd.DataFrame],
    value_col: str,
    metric_label: str = "Sum Insured",
    stacked: bool = True,
    height: int = 330,
):
    """Stacked or grouped monthly bar chart across Domestic, Export, and Inter-Branch."""
    import plotly.graph_objects as go

    months = sorted({
        str(m)
        for df in series_by_category.values()
        if df is not None and not df.empty
        for m in df["Month"].tolist()
    })
    if not months:
        return go.Figure()

    specs = [
        ("domestic", "Domestic (excl. Inter-Branch)", PALETTE["navy"]),
        ("export", "Export", PALETTE["teal"]),
        ("inter_branch", "Inter-Branch", PALETTE["warning_bar"]),
    ]

    fig = go.Figure()
    totals_per_month = [0.0] * len(months)
    all_vals: list[float] = []

    for key, label, color in specs:
        df = series_by_category.get(key)
        lookup = {}
        if df is not None and not df.empty:
            lookup = {str(r["Month"]): float(r[value_col] or 0) for _, r in df.iterrows()}
        y_vals = [lookup.get(m, 0.0) for m in months]
        all_vals.extend(y_vals)
        totals_per_month = [t + y for t, y in zip(totals_per_month, y_vals)]
        fig.add_trace(
            go.Bar(
                name=label,
                x=months,
                y=y_vals,
                marker=dict(color=color, cornerradius=4 if not stacked else 2, line=dict(width=0)),
                customdata=[format_indian_number(v, 2) for v in y_vals],
                hovertemplate=f"{label}: <b>%{{customdata}}</b><extra></extra>",
            )
        )

    scale_ref = totals_per_month if stacked else all_vals
    ticks, tick_labels, tick_lo, tick_hi = _nice_ticks(scale_ref, target_count=5)
    fig.update_yaxes(
        tickmode="array",
        tickvals=ticks,
        ticktext=tick_labels,
        range=[min(0.0, tick_lo), tick_hi * 1.1 if tick_hi > 0 else 1.0],
        gridcolor="#E2E8F0",
        griddash="dot",
        zerolinecolor=PALETTE["border_strong"],
        showline=False,
        tickfont=dict(size=11, color=PALETTE["muted"]),
    )
    fig.update_xaxes(
        type="category",
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11, color=PALETTE["ink_secondary"]),
        tickangle=-30 if len(months) > 9 else 0,
    )
    fig.update_layout(barmode="stack" if stacked else "group", bargap=0.28)
    return _apply_base_layout(fig, height, hovermode="x unified", legend=True, margin=dict(l=8, r=14, t=42, b=16))


def status_breakdown_chart(counts: Mapping[str, int], height: int | None = None):
    """Semantic-colored horizontal bars for reconciliation statuses."""
    import plotly.graph_objects as go

    if not counts:
        return _apply_base_layout(go.Figure(), height or 190)

    items = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    labels = [k.replace("_", " ").title() for k, _ in items]
    vals = [int(v) for _, v in items]
    colors = [_STATUS_COLORS.get(k, PALETTE["slate"]) for k, _ in items]
    total = sum(vals) or 1
    bar_texts = [f"{format_indian_number(v, 0)} · {v / total * 100:.1f}%" for v in vals]

    fig = go.Figure(
        go.Bar(
            x=vals,
            y=labels,
            orientation="h",
            marker=dict(color=colors, cornerradius=6, line=dict(width=0)),
            text=bar_texts,
            textposition="outside",
            textfont=dict(size=11, color=PALETTE["ink_secondary"]),
            cliponaxis=False,
            customdata=[format_indian_number(v, 0) for v in vals],
            hovertemplate="<b>%{y}</b><br>Records: %{customdata}<extra></extra>",
        )
    )
    ticks, tick_labels, _, tick_hi = _nice_ticks(vals, target_count=4)
    fig.update_xaxes(
        tickmode="array",
        tickvals=ticks,
        ticktext=tick_labels,
        range=[0, max(max(vals, default=0), tick_hi) * 1.28 if max(vals, default=0) > 0 else 1],
        gridcolor="#E2E8F0",
        griddash="dot",
        showline=False,
        tickfont=dict(size=10.5, color=PALETTE["muted"]),
    )
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11.5, color=PALETTE["ink"]),
        automargin=True,
    )
    chart_height = height or max(190, 38 * len(items) + 56)
    return _apply_base_layout(fig, chart_height, hovermode="closest", legend=False, margin=dict(l=8, r=24, t=12, b=20))


def storage_audit_chart(tables: Sequence[dict], height: int | None = None):
    """Compare SQLite physical dbstat MB vs JSON payload MB across tables."""
    import plotly.graph_objects as go

    if not tables:
        return _apply_base_layout(go.Figure(), height or 260)

    sorted_tables = sorted(
        tables,
        key=lambda t: max(t.get("dbstat_bytes") or 0, t.get("payload_bytes") or 0),
        reverse=True,
    )
    names = [t["table"] for t in sorted_tables]
    dbstat_mb = [round((t.get("dbstat_bytes") or 0) / (1024 * 1024), 2) for t in sorted_tables]
    payload_mb = [round((t.get("payload_bytes") or 0) / (1024 * 1024), 2) for t in sorted_tables]
    has_dbstat = any(v > 0 for v in dbstat_mb)

    fig = go.Figure()
    if has_dbstat:
        fig.add_trace(
            go.Bar(
                name="Table size (dbstat MB)",
                x=dbstat_mb,
                y=names,
                orientation="h",
                marker=dict(color=PALETTE["navy"], cornerradius=4),
                hovertemplate="<b>%{y}</b><br>dbstat: %{x:,.2f} MB<extra></extra>",
            )
        )
    fig.add_trace(
        go.Bar(
            name="JSON payload (MB)",
            x=payload_mb,
            y=names,
            orientation="h",
            marker=dict(color=PALETTE["teal"], cornerradius=4),
            hovertemplate="<b>%{y}</b><br>Payload JSON: %{x:,.2f} MB<extra></extra>",
        )
    )
    fig.update_layout(barmode="group")
    fig.update_xaxes(
        title=dict(text="Size (MB)", font=dict(size=11, color=PALETTE["muted"])),
        gridcolor="#E2E8F0",
        griddash="dot",
        showline=False,
        tickfont=dict(size=10.5, color=PALETTE["muted"]),
    )
    fig.update_yaxes(
        autorange="reversed",
        showgrid=False,
        linecolor=PALETTE["border"],
        tickfont=dict(size=11, color=PALETTE["ink"], family="Consolas, monospace"),
        automargin=True,
    )
    chart_height = height or max(260, 38 * len(names) + 84)
    return _apply_base_layout(fig, chart_height, hovermode="y unified", legend=True, margin=dict(l=8, r=18, t=42, b=36))
