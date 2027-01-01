"""Database diagnostics, payload audit, WAL checkpoint, backup, and compaction (DB-002..DB-006)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import time

import config
from core.database import get_connection, checkpoint_wal as _checkpoint_wal

_PAYLOAD_AUDIT_TARGETS = (
    ("raw_payloads", "row_json", "Shared HANA content-addressed raw store"),
    ("extraction_run_lines", None, "Shared HANA run-to-payload index"),
    ("sales_documents_current", None, "Shared HANA reconciled state"),
    ("cleaned_sales_current", None, "Shared HANA typed cleaned facts"),
    ("cleaned_sales_validation_current", None, "Shared HANA validation flags"),
    ("cancellation_adjustments", None, "Shared HANA reversal ledger"),
    ("raw_source_rows", "payload_json", "Active source of truth (manual/ops)"),
    ("sales_fact_lines", "source_payload_json", "Legacy v0.3.0 (measure before deciding)"),
    ("cleaned_sales_fact_lines", None, "Standalone v0.3.11 (payload removed)"),
    ("cleaned_sales_validation", None, "Standalone validation layer"),
    ("invoice_master", "source_payload_json", "Active operational (duplicates raw)"),
    ("shipping_bill_records", "source_payload_json", "Active operational (duplicates raw)"),
    ("invoice_shipping_reconciliation", None, "Active reconciliation"),
    ("export_invoices", "source_payload_json", "Legacy v0.1 table"),
    ("edis_shipping_bills", "source_payload_json", "Legacy v0.1 table"),
    ("irm_records", "source_payload_json", "Legacy v0.1 table"),
    ("utilization_records", "source_payload_json", "Legacy v0.1 table"),
)


def _file_size(path: Path | None) -> int:
    return path.stat().st_size if path and path.exists() else 0


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not exists:
        return set()
    return {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _dbstat_sizes(conn: sqlite3.Connection) -> dict[str, int]:
    """Return physical page bytes per table/index when SQLite dbstat is available."""
    try:
        rows = conn.execute(
            "SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name"
        ).fetchall()
        return {row[0]: int(row[1] or 0) for row in rows}
    except sqlite3.OperationalError:
        return {}


def get_database_diagnostics() -> dict:
    """Inspect file sizes, WAL state, table rows, payload JSON bytes, and indexes."""
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured.")
    db_path = Path(config.DATABASE_PATH)
    wal_path = db_path.with_name(db_path.name + "-wal")
    shm_path = db_path.with_name(db_path.name + "-shm")
    free_bytes = shutil.disk_usage(db_path.parent).free if db_path.parent.exists() else 0

    with get_connection() as conn:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        page_count = conn.execute("PRAGMA page_count").fetchone()[0]
        freelist_count = conn.execute("PRAGMA freelist_count").fetchone()[0]
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        dbstat = _dbstat_sizes(conn)

        tables = []
        for table, payload_col, role in _PAYLOAD_AUDIT_TARGETS:
            cols = _table_columns(conn, table)
            if not cols:
                continue
            row_count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            payload_bytes = 0
            if payload_col and payload_col in cols:
                payload_bytes = conn.execute(
                    f'SELECT COALESCE(SUM(LENGTH(CAST("{payload_col}" AS BLOB))), 0) FROM "{table}"'
                ).fetchone()[0]
            tables.append({
                "table": table,
                "role": role,
                "rows": int(row_count),
                "payload_column": payload_col if (payload_col and payload_col in cols) else None,
                "payload_bytes": int(payload_bytes),
                "dbstat_bytes": dbstat.get(table),
            })

        indexes = [
            {"name": row[0], "table": row[1], "sql": row[2]}
            for row in conn.execute(
                "SELECT name, tbl_name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL ORDER BY tbl_name, name"
            )
        ]

    return {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "database_path": str(db_path),
        "db_bytes": _file_size(db_path),
        "wal_bytes": _file_size(wal_path),
        "shm_bytes": _file_size(shm_path),
        "free_disk_bytes": int(free_bytes),
        "page_size": int(page_size),
        "page_count": int(page_count),
        "freelist_count": int(freelist_count),
        "reclaimable_bytes": int(page_size * freelist_count),
        "journal_mode": str(journal_mode),
        "dbstat_available": bool(dbstat),
        "tables": tables,
        "index_count": len(indexes),
        "indexes": indexes,
    }


def record_diagnostics_snapshot(diag: dict | None = None) -> Path:
    """Append a compact diagnostics snapshot to the private database folder."""
    if config.DATABASE_DIR is None:
        raise RuntimeError("Database folder has not been configured.")
    snapshot = diag or get_database_diagnostics()
    slim = {
        "captured_at": snapshot["captured_at"],
        "db_bytes": snapshot["db_bytes"],
        "wal_bytes": snapshot["wal_bytes"],
        "reclaimable_bytes": snapshot["reclaimable_bytes"],
        "tables": [
            {"table": t["table"], "rows": t["rows"], "payload_bytes": t["payload_bytes"]}
            for t in snapshot["tables"]
        ],
    }
    log_path = Path(config.DATABASE_DIR) / "db_baseline_history.jsonl"
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(slim) + "\n")
    return log_path


def run_integrity_and_fk_check() -> dict:
    """Run SQLite integrity and foreign-key verification."""
    with get_connection() as conn:
        integrity_rows = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
        fk_errors = [dict(row) for row in conn.execute("PRAGMA foreign_key_check").fetchall()]
    ok = (integrity_rows == ["ok"]) and not fk_errors
    return {
        "ok": ok,
        "integrity": integrity_rows,
        "foreign_key_errors": fk_errors,
    }


def checkpoint_wal(mode: str = "TRUNCATE") -> dict:
    """Checkpoint the SQLite WAL file and report frame counts."""
    return _checkpoint_wal(mode=mode)


def create_online_backup(label: str = "manual") -> Path:
    """Create a consistent SQLite backup beside the active database using conn.backup()."""
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured.")
    db_path = Path(config.DATABASE_PATH)
    safe_label = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in label).strip("_") or "manual"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(f"{db_path.stem}_backup_{safe_label}_{stamp}{db_path.suffix}")
    with get_connection() as conn:
        backup_conn = sqlite3.connect(str(backup_path))
        try:
            conn.backup(backup_conn)
            backup_conn.commit()
        finally:
            backup_conn.close()
    return backup_path


def compact_database() -> dict:
    """Preflight disk space, create an online backup, then run VACUUM + PRAGMA optimize."""
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured.")
    db_path = Path(config.DATABASE_PATH)
    before_bytes = _file_size(db_path)
    free_bytes = shutil.disk_usage(db_path.parent).free
    required_bytes = int(before_bytes * 2.2)
    if before_bytes and free_bytes < required_bytes:
        raise RuntimeError(
            f"Insufficient free disk space to compact safely. "
            f"Available: {free_bytes:,} bytes; recommended: {required_bytes:,} bytes."
        )
    backup_path = create_online_backup(label="pre_compact")
    wal_result = checkpoint_wal("TRUNCATE")
    t0 = time.monotonic()
    with get_connection() as conn:
        conn.commit()
        conn.execute("VACUUM")
        conn.execute("PRAGMA optimize")
    elapsed_ms = round((time.monotonic() - t0) * 1000, 1)
    after_bytes = _file_size(db_path)
    return {
        "backup_path": str(backup_path),
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "saved_bytes": before_bytes - after_bytes,
        "elapsed_ms": elapsed_ms,
        "wal_checkpoint": wal_result,
    }


def measure_query_plans() -> list[dict]:
    """Capture timing and EXPLAIN QUERY PLAN for core analytical and reconciliation queries."""
    queries = [
        (
            "sales_monthly_summary",
            """SELECT substr(f.invoice_date,1,7) AS month, SUM(COALESCE(f.total_amount,0))
               FROM cleaned_sales_fact_lines f
               JOIN source_batches b ON b.batch_id=f.source_batch_id
               WHERE b.status!='VOIDED' AND f.invoice_date IS NOT NULL
               GROUP BY substr(f.invoice_date,1,7) ORDER BY month""",
            (),
        ),
        (
            "sales_product_prefix_search",
            """SELECT COUNT(*) FROM cleaned_sales_fact_lines f
               JOIN source_batches b ON b.batch_id=f.source_batch_id
               WHERE b.status!='VOIDED' AND f.product_code LIKE ? ESCAPE '\\'""",
            ("P%",),
        ),
        (
            "transit_domestic_monthly",
            """SELECT substr(f.invoice_date,1,7) AS month, SUM(COALESCE(f.total_amount,0))
               FROM cleaned_sales_fact_lines f
               JOIN source_batches b ON b.batch_id=f.source_batch_id
               WHERE b.status!='VOIDED' AND f.invoice_date IS NOT NULL
                 AND COALESCE(f.sale_category,'') NOT IN ('Bank Charges','Marketing')
                 AND f.sale_type='Domestic' AND COALESCE(f.sale_classification,'')!='Inter-Branch Sale'
               GROUP BY substr(f.invoice_date,1,7) ORDER BY month""",
            (),
        ),
        (
            "reconciliation_active_page",
            """SELECT r.reconciliation_id, r.status
               FROM invoice_shipping_reconciliation r
               LEFT JOIN invoice_master i ON i.invoice_id=r.invoice_id
               LEFT JOIN source_batches ib ON ib.batch_id=i.source_batch_id
               LEFT JOIN shipping_bill_records s ON s.shipping_bill_id=r.shipping_bill_id
               LEFT JOIN source_batches sb ON sb.batch_id=s.source_batch_id
               WHERE (r.invoice_id IS NULL OR ib.status!='VOIDED')
                 AND (r.shipping_bill_id IS NULL OR sb.status!='VOIDED')
               ORDER BY i.invoice_date DESC, i.invoice_no LIMIT 250""",
            (),
        ),
    ]
    results = []
    with get_connection() as conn:
        for name, sql, params in queries:
            try:
                plan = [row[3] for row in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()]
                t0 = time.monotonic()
                conn.execute(sql, params).fetchall()
                elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
                results.append({"query": name, "elapsed_ms": elapsed_ms, "plan": plan, "error": None})
            except sqlite3.OperationalError as exc:
                results.append({"query": name, "elapsed_ms": None, "plan": [], "error": str(exc)})
    return results
