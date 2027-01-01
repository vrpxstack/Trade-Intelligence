"""Shared design tokens, offline-first stylesheet, and brand mark for Trade Intelligence."""
from __future__ import annotations

APP_VERSION = "v0.3.13"

PALETTE = {
    "navy_dark": "#143655",
    "navy": "#1F4E78",
    "navy_soft": "#E8F0F8",
    "teal": "#0EA5A4",
    "teal_dark": "#0F766E",
    "teal_soft": "#E6F7F6",
    "sky": "#0284C7",
    "sky_soft": "#E0F2FE",
    "slate": "#64748B",
    "slate_light": "#CBD5E1",
    "canvas": "#F4F7FB",
    "surface": "#FFFFFF",
    "surface_subtle": "#F8FAFC",
    "sidebar_bg": "#EEF3F8",
    "border": "#DCE4EE",
    "border_strong": "#C3D0DF",
    "ink": "#0F2338",
    "ink_secondary": "#334155",
    "muted": "#52657A",
    "success": "#065F46",
    "success_bg": "#ECFDF5",
    "success_border": "#A7F3D0",
    "success_bar": "#10B981",
    "warning": "#92400E",
    "warning_bg": "#FFFBEB",
    "warning_border": "#FDE68A",
    "warning_bar": "#D97706",
    "danger": "#991B1B",
    "danger_bg": "#FEF2F2",
    "danger_border": "#FECACA",
    "danger_bar": "#DC2626",
}

CHART_SEQUENCE = [
    "#1F4E78",  # Navy
    "#0EA5A4",  # Teal
    "#0284C7",  # Sky
    "#D97706",  # Amber
    "#475569",  # Slate
    "#0F766E",  # Deep Teal
    "#3B82F6",  # Blue
    "#B45309",  # Ochre
]

LOGO_SVG = (
    '<svg width="30" height="30" viewBox="0 0 32 32" fill="none" '
    'xmlns="http://www.w3.org/2000/svg" aria-hidden="true" focusable="false">'
    '<rect width="32" height="32" rx="8" fill="#1F4E78"/>'
    '<rect x="7" y="17" width="4.5" height="8" rx="1.5" fill="#93C5FD"/>'
    '<rect x="13.75" y="12" width="4.5" height="13" rx="1.5" fill="#38BDF8"/>'
    '<rect x="20.5" y="7" width="4.5" height="18" rx="1.5" fill="#2DD4BF"/>'
    '<path d="M7 13.5L15 8.5L22.5 5.5" stroke="#FFFFFF" stroke-width="1.75" '
    'stroke-linecap="round" stroke-linejoin="round" opacity="0.9"/>'
    '</svg>'
)

_CSS = """
<style>
:root {
  --ti-navy-dark: #143655;
  --ti-navy: #1F4E78;
  --ti-navy-soft: #E8F0F8;
  --ti-teal: #0EA5A4;
  --ti-teal-dark: #0F766E;
  --ti-teal-soft: #E6F7F6;
  --ti-sky: #0284C7;
  --ti-canvas: #F4F7FB;
  --ti-surface: #FFFFFF;
  --ti-subtle: #F8FAFC;
  --ti-sidebar: #EEF3F8;
  --ti-border: #DCE4EE;
  --ti-border-strong: #C3D0DF;
  --ti-ink: #0F2338;
  --ti-ink-2: #334155;
  --ti-muted: #52657A;
  --ti-ok-ink: #065F46;
  --ti-ok-bg: #ECFDF5;
  --ti-ok-bd: #A7F3D0;
  --ti-warn-ink: #92400E;
  --ti-warn-bg: #FFFBEB;
  --ti-warn-bd: #FDE68A;
  --ti-err-ink: #991B1B;
  --ti-err-bg: #FEF2F2;
  --ti-err-bd: #FECACA;
  --ti-font-display: "Bahnschrift", "Segoe UI", system-ui, -apple-system, sans-serif;
  --ti-font-body: "Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
  --ti-font-mono: "Consolas", ui-monospace, SFMono-Regular, monospace;
  --ti-radius-sm: 6px;
  --ti-radius-md: 10px;
  --ti-radius-pill: 999px;
}

/* Global typography & compact workspace canvas */
html, body, [data-testid="stAppViewContainer"] {
  font-family: var(--ti-font-body);
  color: var(--ti-ink);
  background-color: var(--ti-canvas);
}

.block-container {
  padding-top: 1.5rem !important;
  padding-bottom: 2.5rem !important;
  padding-left: 1.75rem !important;
  padding-right: 1.75rem !important;
  max-width: 1480px !important;
}

/* Subtle sidebar styling */
section[data-testid="stSidebar"] {
  background-color: var(--ti-sidebar);
  border-right: 1px solid var(--ti-border);
}

section[data-testid="stSidebar"] .block-container {
  padding-top: 1.25rem !important;
  padding-left: 1rem !important;
  padding-right: 1rem !important;
}

/* Hide default sidebar decorative header gap */
[data-testid="stSidebarHeader"] {
  padding-top: 0.75rem;
  padding-bottom: 0.25rem;
}

/* Navigation pill styling for sidebar radio */
section[data-testid="stSidebar"] div[role="radiogroup"] > label {
  padding: 0.5rem 0.75rem;
  border-radius: var(--ti-radius-sm);
  margin-bottom: 0.25rem;
  border: 1px solid transparent;
  transition: background-color 120ms ease, border-color 120ms ease;
}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
  background-color: #E2EBF4;
}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
  background-color: var(--ti-navy);
  border-color: var(--ti-navy);
}

section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p,
section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) span {
  color: #FFFFFF !important;
  font-weight: 600 !important;
}

section[data-testid="stSidebar"] label[data-baseweb="radio"]:has(input:checked) > div:first-child {
  border-color: #FFFFFF !important;
}

section[data-testid="stSidebar"] label[data-baseweb="radio"]:has(input:checked) > div:first-child > div {
  background-color: #38BDF8 !important;
}

/* Crisp subtle styling for secondary buttons and expanders */
button[data-testid="stBaseButton-secondary"],
button[kind="secondary"] {
  background-color: var(--ti-surface);
  border-color: var(--ti-border-strong);
  color: var(--ti-navy-dark);
}

div[data-testid="stExpander"] {
  background-color: var(--ti-surface);
  border: 1px solid var(--ti-border);
  border-radius: var(--ti-radius-md);
}

/* Visible focus rings for keyboard navigation */
button:focus-visible,
a:focus-visible,
input:focus-visible,
select:focus-visible,
textarea:focus-visible,
[role="tab"]:focus-visible,
[role="radio"]:focus-visible {
  outline: 2px solid var(--ti-sky) !important;
  outline-offset: 2px !important;
}

/* Keep native Streamlit metrics crisp & non-clipping */
div[data-testid="stMetric"] {
  background: var(--ti-surface);
  border: 1px solid var(--ti-border);
  border-radius: var(--ti-radius-md);
  padding: 0.75rem 1rem;
  min-width: 0;
}

div[data-testid="stMetricValue"] {
  font-variant-numeric: tabular-nums;
  white-space: normal !important;
  overflow: visible !important;
  overflow-wrap: anywhere !important;
  line-height: 1.2 !important;
  font-size: clamp(1.05rem, 1.8vw, 1.55rem) !important;
  color: var(--ti-navy-dark);
}

/* Sidebar brand lockup */
.ti-brand {
  display: flex;
  align-items: center;
  gap: 0.65rem;
  padding: 0.25rem 0.25rem 0.85rem 0.25rem;
  margin-bottom: 0.75rem;
  border-bottom: 1px solid var(--ti-border);
}

.ti-brand-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.ti-brand-name {
  font-family: var(--ti-font-display);
  font-size: 1.05rem;
  font-weight: 700;
  color: var(--ti-navy-dark);
  letter-spacing: -0.01em;
  line-height: 1.15;
}

.ti-brand-meta {
  font-family: var(--ti-font-mono);
  font-size: 0.7rem;
  color: var(--ti-muted);
  margin-top: 0.1rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Sidebar DB footer card */
.ti-sb-footer {
  margin-top: 1.25rem;
  padding: 0.75rem;
  border-radius: var(--ti-radius-md);
  background: var(--ti-surface);
  border: 1px solid var(--ti-border);
  font-size: 0.76rem;
  color: var(--ti-ink-2);
  line-height: 1.4;
}

.ti-sb-footer strong {
  display: block;
  color: var(--ti-navy-dark);
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 0.2rem;
}

.ti-sb-dbpath {
  font-family: var(--ti-font-mono);
  font-size: 0.7rem;
  color: var(--ti-muted);
  word-break: break-all;
}

/* Page header */
.ti-page-header {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 0.75rem;
  padding-bottom: 0.85rem;
  margin-bottom: 1rem;
  border-bottom: 1px solid var(--ti-border);
}

.ti-page-header h1 {
  font-family: var(--ti-font-display);
  font-size: clamp(1.45rem, 2.2vw, 1.9rem);
  font-weight: 700;
  color: var(--ti-navy-dark);
  letter-spacing: -0.02em;
  line-height: 1.15;
  margin: 0;
  padding: 0;
}

.ti-page-sub {
  font-size: 0.88rem;
  color: var(--ti-muted);
  margin: 0.25rem 0 0 0;
  line-height: 1.4;
}

.ti-badge-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.4rem;
}

/* Section headers */
.ti-section-head {
  margin: 1.25rem 0 0.6rem 0;
}

.ti-section-head h2 {
  font-family: var(--ti-font-display);
  font-size: 1.12rem;
  font-weight: 700;
  color: var(--ti-navy-dark);
  letter-spacing: -0.01em;
  margin: 0;
  padding: 0;
  line-height: 1.25;
}

.ti-section-head h3 {
  font-family: var(--ti-font-display);
  font-size: 0.98rem;
  font-weight: 600;
  color: var(--ti-navy-dark);
  margin: 0;
  padding: 0;
  line-height: 1.25;
}

.ti-section-sub {
  font-size: 0.8rem;
  color: var(--ti-muted);
  margin: 0.15rem 0 0 0;
  line-height: 1.35;
}

/* Status pills */
.ti-pill {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.2rem 0.6rem;
  border-radius: var(--ti-radius-pill);
  font-size: 0.74rem;
  font-weight: 600;
  line-height: 1.25;
  border: 1px solid var(--ti-border);
  background: var(--ti-surface);
  color: var(--ti-ink-2);
  white-space: nowrap;
}

.ti-pill-navy { background: var(--ti-navy-soft); border-color: #BCD4EC; color: var(--ti-navy-dark); }
.ti-pill-teal { background: var(--ti-teal-soft); border-color: #99E2DF; color: var(--ti-teal-dark); }
.ti-pill-success { background: var(--ti-ok-bg); border-color: var(--ti-ok-bd); color: var(--ti-ok-ink); }
.ti-pill-warning { background: var(--ti-warn-bg); border-color: var(--ti-warn-bd); color: var(--ti-warn-ink); }
.ti-pill-danger { background: var(--ti-err-bg); border-color: var(--ti-err-bd); color: var(--ti-err-ink); }

/* Responsive KPI grid */
.ti-kpi-grid {
  display: grid;
  grid-template-columns: repeat(var(--ti-kpi-cols, 4), minmax(0, 1fr));
  gap: 0.75rem;
  margin-bottom: 0.85rem;
}

.ti-kpi-card {
  background: var(--ti-surface);
  border: 1px solid var(--ti-border);
  border-top: 3px solid var(--ti-navy);
  border-radius: var(--ti-radius-md);
  padding: 0.8rem 0.95rem;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.ti-kpi-card[data-accent="teal"] { border-top-color: var(--ti-teal); }
.ti-kpi-card[data-accent="success"] { border-top-color: #10B981; }
.ti-kpi-card[data-accent="warning"] { border-top-color: #D97706; }
.ti-kpi-card[data-accent="danger"] { border-top-color: #DC2626; }
.ti-kpi-card[data-accent="slate"] { border-top-color: #64748B; }

.ti-kpi-label {
  font-size: 0.74rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--ti-muted);
  line-height: 1.25;
}

.ti-kpi-value {
  font-family: var(--ti-font-display);
  font-size: clamp(1.15rem, 1.8vw, 1.55rem);
  font-weight: 700;
  color: var(--ti-navy-dark);
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  overflow-wrap: anywhere;
}

.ti-kpi-sub {
  font-size: 0.76rem;
  color: var(--ti-muted);
  font-variant-numeric: tabular-nums;
  line-height: 1.3;
  overflow-wrap: anywhere;
}

.ti-kpi-delta {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  align-self: flex-start;
  margin-top: 0.2rem;
  padding: 0.12rem 0.45rem;
  border-radius: var(--ti-radius-pill);
  font-size: 0.72rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.ti-kpi-delta.up { background: var(--ti-ok-bg); color: var(--ti-ok-ink); border: 1px solid var(--ti-ok-bd); }
.ti-kpi-delta.down { background: var(--ti-err-bg); color: var(--ti-err-ink); border: 1px solid var(--ti-err-bd); }
.ti-kpi-delta.flat { background: var(--ti-subtle); color: var(--ti-ink-2); border: 1px solid var(--ti-border); }

/* Chart card frame */
.ti-chart-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.4rem;
  margin: 0.25rem 0 0.2rem 0;
}

.ti-chart-title {
  font-family: var(--ti-font-display);
  font-size: 0.98rem;
  font-weight: 700;
  color: var(--ti-navy-dark);
  margin: 0;
}

.ti-chart-meta {
  font-size: 0.76rem;
  color: var(--ti-muted);
}

/* Lightweight semantic HTML summary table */
.ti-table-wrap {
  width: 100%;
  overflow-x: auto;
  background: var(--ti-surface);
  border: 1px solid var(--ti-border);
  border-radius: var(--ti-radius-md);
  margin-bottom: 0.75rem;
  -webkit-overflow-scrolling: touch;
}

.ti-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.82rem;
  color: var(--ti-ink);
  font-variant-numeric: tabular-nums;
}

.ti-table caption {
  text-align: left;
  padding: 0.55rem 0.8rem 0.35rem 0.8rem;
  font-size: 0.76rem;
  font-weight: 600;
  color: var(--ti-muted);
  border-bottom: 1px solid var(--ti-border);
  background: var(--ti-subtle);
}

.ti-table thead th {
  position: sticky;
  top: 0;
  background: var(--ti-subtle);
  color: var(--ti-ink-2);
  font-size: 0.73rem;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.03em;
  text-align: left;
  padding: 0.55rem 0.8rem;
  border-bottom: 1px solid var(--ti-border-strong);
  white-space: nowrap;
}

.ti-table thead th.num,
.ti-table tbody td.num,
.ti-table tfoot td.num {
  text-align: right;
  white-space: nowrap;
}

.ti-table tbody td {
  padding: 0.5rem 0.8rem;
  border-bottom: 1px solid #EDF2F7;
  vertical-align: top;
}

.ti-table tbody tr:nth-child(even) {
  background: #FAFBFD;
}

.ti-table tbody tr:hover {
  background: #F0F6FC;
}

.ti-table tbody tr:last-child td {
  border-bottom: none;
}

.ti-table tfoot td {
  padding: 0.58rem 0.8rem;
  font-weight: 700;
  color: var(--ti-navy-dark);
  background: var(--ti-navy-soft);
  border-top: 1px solid #BCD4EC;
}

/* Empty state card */
.ti-empty {
  background: var(--ti-surface);
  border: 1px dashed var(--ti-border-strong);
  border-radius: var(--ti-radius-md);
  padding: 1.5rem 1.25rem;
  text-align: center;
  margin: 0.5rem 0 0.75rem 0;
}

.ti-empty-title {
  font-family: var(--ti-font-display);
  font-size: 0.98rem;
  font-weight: 700;
  color: var(--ti-navy-dark);
  margin: 0 0 0.25rem 0;
}

.ti-empty-desc {
  font-size: 0.84rem;
  color: var(--ti-muted);
  margin: 0;
  max-width: 56ch;
  margin-left: auto;
  margin-right: auto;
  line-height: 1.45;
}

/* Active filter chips strip */
.ti-chip-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  margin: 0.25rem 0 0.75rem 0;
}

.ti-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.25rem;
  padding: 0.16rem 0.55rem;
  border-radius: var(--ti-radius-pill);
  background: var(--ti-navy-soft);
  border: 1px solid #BCD4EC;
  color: var(--ti-navy-dark);
  font-size: 0.73rem;
  font-weight: 600;
}

/* Compact tabs */
button[data-baseweb="tab"] {
  font-weight: 600 !important;
  font-size: 0.86rem !important;
  padding: 0.5rem 0.9rem !important;
}

/* Responsive breakpoints */
@media (max-width: 1100px) {
  .ti-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .block-container {
    padding-left: 0.9rem !important;
    padding-right: 0.9rem !important;
    padding-top: 1rem !important;
  }
  .ti-kpi-grid {
    grid-template-columns: 1fr;
  }
  .ti-page-header {
    flex-direction: column;
    align-items: flex-start;
  }
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
  }
}
</style>
"""


def inject_theme() -> None:
    """Inject the shared lightweight stylesheet once per Streamlit script run."""
    import streamlit as st
    st.markdown(_CSS, unsafe_allow_html=True)
