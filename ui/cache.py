"""Centralized Streamlit data caches and invalidation across all workspaces."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import config
from core.database import get_connection
from core.db_maintenance_service import get_database_diagnostics
from core.reconciliation_service import (
    get_reconciliation_count,
    get_reconciliation_statuses,
)
from core.sales_analytics_service import (
    get_sales_breakdown,
    get_sales_dashboard_bundle,
    get_sales_explorer_meta,
    get_sales_filter_options,
    get_sales_period_comparison,
    get_sales_row_count,
    get_sector_mappings,
)
from core.transit_insurance_service import (
    get_transit_meta,
    get_transit_monthly_sales_fast,
)


def db_key() -> str:
    return str(config.DATABASE_PATH or "")


def _freeze_filters(filters: dict) -> tuple:
    """Convert filter dict into a deterministic hashable cache key."""
    items = []
    for k in sorted(filters.keys()):
        v = filters[k]
        if isinstance(v, (list, set)):
            v = tuple(sorted(str(x) for x in v))
        elif isinstance(v, tuple):
            v = tuple(str(x) for x in v)
        elif v is None:
            v = ""
        else:
            v = str(v)
        items.append((k, v))
    return tuple(items)


# --- Data Management ---

@st.cache_data(ttl=60, show_spinner=False)
def cached_batches(key: str) -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT batch_id, source_type, file_name, imported_at, row_count, status "
            "FROM source_batches ORDER BY batch_id DESC",
            conn,
        )


@st.cache_data(ttl=60, show_spinner=False)
def cached_normalization_stats(key: str) -> dict:
    with get_connection() as conn:
        invoice_count = conn.execute(
            "SELECT COUNT(*) FROM invoice_master i JOIN source_batches b "
            "ON b.batch_id=i.source_batch_id WHERE b.status!='VOIDED'"
        ).fetchone()[0]
        shipping_count = conn.execute(
            "SELECT COUNT(*) FROM shipping_bill_records s JOIN source_batches b "
            "ON b.batch_id=s.source_batch_id WHERE b.status!='VOIDED'"
        ).fetchone()[0]
        run_count = conn.execute("SELECT COUNT(*) FROM normalization_runs").fetchone()[0]
    return {
        "invoice_count": int(invoice_count or 0),
        "shipping_count": int(shipping_count or 0),
        "run_count": int(run_count or 0),
    }


@st.cache_data(ttl=60, show_spinner=False)
def cached_reconciliation_overview(key: str) -> dict:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT r.status, COUNT(*) AS cnt
               FROM invoice_shipping_reconciliation r
               LEFT JOIN invoice_master i ON i.invoice_id=r.invoice_id
               LEFT JOIN source_batches bi ON bi.batch_id=i.source_batch_id
               LEFT JOIN shipping_bill_records s ON s.shipping_bill_id=r.shipping_bill_id
               LEFT JOIN source_batches bs ON bs.batch_id=s.source_batch_id
               WHERE (r.invoice_id IS NULL OR bi.status!='VOIDED')
                 AND (r.shipping_bill_id IS NULL OR bs.status!='VOIDED')
               GROUP BY r.status
               ORDER BY cnt DESC"""
        ).fetchall()
    return {r["status"]: int(r["cnt"]) for r in rows}


@st.cache_data(ttl=60, show_spinner=False)
def cached_reconciliation_statuses(key: str) -> list[str]:
    return get_reconciliation_statuses()


@st.cache_data(ttl=60, show_spinner=False)
def cached_reconciliation_count(key: str, status: str) -> int:
    return int(get_reconciliation_count(status))


# --- Sales Explorer ---

@st.cache_data(ttl=120, show_spinner=False)
def cached_sales_meta(key: str) -> dict:
    return get_sales_explorer_meta()


@st.cache_data(ttl=300, show_spinner=False)
def cached_sales_filter_options(key: str) -> dict:
    return get_sales_filter_options()


@st.cache_data(ttl=120, show_spinner=False)
def _cached_dashboard_bundle_inner(key: str, frozen_filters: tuple, division_limit: int) -> dict:
    filters = _thaw_filters(frozen_filters)
    return get_sales_dashboard_bundle(filters, division_limit=division_limit)


def cached_sales_dashboard_bundle(key: str, filters: dict, division_limit: int = 15) -> dict:
    return _cached_dashboard_bundle_inner(key, _freeze_filters(filters), division_limit)


@st.cache_data(ttl=120, show_spinner=False)
def _cached_breakdown_inner(key: str, field: str, frozen_filters: tuple, limit: int) -> list[dict]:
    return get_sales_breakdown(field, _thaw_filters(frozen_filters), limit)


def cached_sales_breakdown(key: str, field: str, filters: dict, limit: int) -> list[dict]:
    return _cached_breakdown_inner(key, field, _freeze_filters(filters), limit)


@st.cache_data(ttl=120, show_spinner=False)
def _cached_row_count_inner(key: str, frozen_filters: tuple) -> int:
    return int(get_sales_row_count(_thaw_filters(frozen_filters)))


def cached_sales_row_count(key: str, filters: dict) -> int:
    return _cached_row_count_inner(key, _freeze_filters(filters))


@st.cache_data(ttl=120, show_spinner=False)
def _cached_comparison_inner(key: str, frozen_filters: tuple, month: str, mode: str) -> dict:
    return get_sales_period_comparison(_thaw_filters(frozen_filters), month, mode)


def cached_sales_comparison(key: str, filters: dict, month: str, mode: str) -> dict:
    return _cached_comparison_inner(key, _freeze_filters(filters), month, mode)


@st.cache_data(ttl=120, show_spinner=False)
def cached_sector_mappings(key: str) -> list[dict]:
    return get_sector_mappings()


@st.cache_data(ttl=120, show_spinner=False)
def cached_cleaner_validation_review(key: str) -> pd.DataFrame:
    with get_connection() as conn:
        return pd.read_sql_query(
            """SELECT v.source_excel_row AS [Source Row], v.invoice_no AS [Invoice No],
                v.party_code AS [Party Code], v.product_code AS [Product Code], v.cgst_validation AS [CGST],
                v.sgst_validation AS [SGST], v.igst_validation AS [IGST], v.validation_status AS [Status],
                v.validation_details AS [Details], v.duplicate_invoice_item AS [Duplicate],
                v.reconciliation_difference AS [Reconciliation Difference]
                FROM cleaned_sales_validation v JOIN source_batches b ON b.batch_id=v.source_batch_id
                WHERE b.status!='VOIDED' AND v.validation_status='Review'
                ORDER BY v.source_batch_id DESC, v.source_excel_row LIMIT 1000""",
            conn,
        )


# --- Transit Insurance ---

@st.cache_data(ttl=120, show_spinner=False)
def cached_transit_meta(key: str) -> dict:
    return get_transit_meta()


@st.cache_data(ttl=120, show_spinner=False)
def cached_transit_monthly(
    key: str,
    start_date: str | None,
    end_date: str | None,
    division: tuple[str, ...],
    branch: tuple[str, ...],
) -> dict:
    return get_transit_monthly_sales_fast(start_date, end_date, list(division), list(branch))


# --- Database Diagnostics ---

@st.cache_data(ttl=180, show_spinner=False)
def cached_db_diagnostics(key: str) -> dict:
    return get_database_diagnostics()


def _thaw_filters(frozen: tuple) -> dict:
    out = {}
    multi_keys = {"division", "branch", "product_family", "sector", "sale_type", "sale_nature", "sale_category"}
    for k, v in frozen:
        if k in multi_keys:
            out[k] = list(v) if isinstance(v, tuple) else []
        else:
            out[k] = v or None
    return out


_SALES_CACHES = (
    cached_sales_meta,
    cached_sales_filter_options,
    _cached_dashboard_bundle_inner,
    _cached_breakdown_inner,
    _cached_row_count_inner,
    _cached_comparison_inner,
    cached_sector_mappings,
    cached_cleaner_validation_review,
    cached_transit_meta,
    cached_transit_monthly,
)

_DATA_MGMT_CACHES = (
    cached_batches,
    cached_normalization_stats,
    cached_reconciliation_overview,
    cached_reconciliation_statuses,
    cached_reconciliation_count,
)


def clear_sales_caches() -> None:
    for fn in _SALES_CACHES:
        fn.clear()


def clear_data_management_caches() -> None:
    for fn in _DATA_MGMT_CACHES:
        fn.clear()


def clear_diagnostics_cache() -> None:
    cached_db_diagnostics.clear()


def clear_all_data_caches() -> None:
    clear_sales_caches()
    clear_data_management_caches()
    clear_diagnostics_cache()
