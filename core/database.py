import re
import sqlite3
import time
import shutil
from datetime import datetime
from contextlib import contextmanager
from pathlib import Path
import config

# A longer timeout helps when Streamlit reruns or SAP-Daily-Sales-Automation
# holds a brief WAL write transaction.
SQLITE_TIMEOUT_SECONDS = 60
SQLITE_BUSY_TIMEOUT_MS = 60000
INIT_RETRIES = 8

_LEGACY_MIG_INSERT_RE = re.compile(
    r"INSERT\s+OR\s+IGNORE\s+INTO\s+schema_migrations\s*\(\s*version\s*\)\s*VALUES\s*\([^)]+\)\s*;?",
    re.IGNORECASE,
)

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS source_batches (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL,
    file_name TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    row_count INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'IMPORTED',
    notes TEXT,
    UNIQUE(source_type, file_sha256)
);

CREATE TABLE IF NOT EXISTS raw_source_rows (
    raw_row_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    source_row_number INTEGER,
    payload_json TEXT NOT NULL,
    UNIQUE(batch_id, source_row_number)
);

CREATE TABLE IF NOT EXISTS export_invoices (
    invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_batch_id INTEGER REFERENCES source_batches(batch_id),
    invoice_no TEXT NOT NULL,
    invoice_date TEXT,
    party_name TEXT,
    bill_to_customer TEXT,
    bill_to_address TEXT,
    ship_to_customer TEXT,
    ship_to_address TEXT,
    currency TEXT,
    invoice_value TEXT,
    source_payload_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_export_invoice_no ON export_invoices(invoice_no);

CREATE TABLE IF NOT EXISTS irm_records (
    irm_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_batch_id INTEGER REFERENCES source_batches(batch_id),
    irm_reference TEXT NOT NULL,
    remittance_date TEXT,
    currency TEXT,
    amount TEXT,
    outstanding_amount TEXT,
    available_amount TEXT,
    remitter_name TEXT,
    remittance_type TEXT,
    source_payload_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_irm_reference ON irm_records(irm_reference);

CREATE TABLE IF NOT EXISTS edis_shipping_bills (
    edis_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_batch_id INTEGER REFERENCES source_batches(batch_id),
    invoice_no TEXT,
    shipping_bill_no TEXT,
    shipping_bill_date TEXT,
    leo_date TEXT,
    fob_currency_code TEXT,
    export_bill_value TEXT,
    source_payload_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_edis_invoice_no ON edis_shipping_bills(invoice_no);
CREATE INDEX IF NOT EXISTS idx_edis_shipping_bill_no ON edis_shipping_bills(shipping_bill_no);

CREATE TABLE IF NOT EXISTS invoice_irm_allocations (
    allocation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES export_invoices(invoice_id),
    irm_id INTEGER NOT NULL REFERENCES irm_records(irm_id),
    allocated_amount TEXT NOT NULL,
    currency TEXT NOT NULL,
    allocation_date TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    allocation_source TEXT NOT NULL DEFAULT 'MANUAL',
    settlement_status TEXT NOT NULL DEFAULT 'PENDING',
    remarks TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_alloc_invoice ON invoice_irm_allocations(invoice_id);
CREATE INDEX IF NOT EXISTS idx_alloc_irm ON invoice_irm_allocations(irm_id);

CREATE TABLE IF NOT EXISTS utilization_records (
    utilization_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_batch_id INTEGER REFERENCES source_batches(batch_id),
    trracs_no TEXT,
    remittance_amount TEXT,
    remittance_utilized TEXT,
    remittance_pending TEXT,
    remittance_date TEXT,
    export_type TEXT,
    ad_bill_no TEXT,
    shipping_bill_no TEXT,
    shipping_bill_date TEXT,
    invoice_no TEXT,
    invoice_serial_no TEXT,
    port_code TEXT,
    form_no TEXT,
    ad_code TEXT,
    ie_code TEXT,
    ebrc_no TEXT,
    account_no TEXT,
    realized_amount TEXT,
    banking_charges TEXT,
    realization_date TEXT,
    realized_currency_code TEXT,
    realization_status TEXT,
    remitter_name TEXT,
    remitter_country TEXT,
    process_flag TEXT,
    source_payload_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_util_invoice_no ON utilization_records(invoice_no);
CREATE INDEX IF NOT EXISTS idx_util_trracs_no ON utilization_records(trracs_no);
CREATE INDEX IF NOT EXISTS idx_util_shipping_bill_no ON utilization_records(shipping_bill_no);

CREATE TABLE IF NOT EXISTS insurance_declarations (
    declaration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    financial_year TEXT NOT NULL,
    declaration_month TEXT NOT NULL,
    basis TEXT,
    amount TEXT,
    status TEXT NOT NULL DEFAULT 'DRAFT',
    snapshot_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    action TEXT NOT NULL,
    before_json TEXT,
    after_json TEXT,
    reason TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

@contextmanager
def get_connection():
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured. Select a database folder in the application first.")
    conn = sqlite3.connect(
        str(config.DATABASE_PATH),
        timeout=SQLITE_TIMEOUT_SECONDS,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@contextmanager
def get_readonly_connection():
    """Open SQLite in read-only URI mode so analytics reads never block scheduled HANA writes."""
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured. Select a database folder in the application first.")
    db_path = Path(config.DATABASE_PATH).resolve()
    if not db_path.exists():
        raise FileNotFoundError(f"Database file not found: {db_path}")
    uri = f"{db_path.as_uri()}?mode=ro"
    conn = sqlite3.connect(
        uri,
        uri=True,
        timeout=SQLITE_TIMEOUT_SECONDS,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA query_only = ON")
    try:
        yield conn
    finally:
        conn.close()


def get_db_file_signature() -> str:
    """Fast lock-free signature detecting external WAL commits from SAP-Daily-Sales-Automation."""
    if config.DATABASE_PATH is None:
        return ""
    db_path = Path(config.DATABASE_PATH)
    parts = [str(db_path)]
    for candidate in (db_path, db_path.with_name(db_path.name + "-wal")):
        try:
            st = candidate.stat()
            parts.append(f"{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            parts.append("0:0")
    return "|".join(parts)


def is_shared_hana_db(conn: sqlite3.Connection | None = None) -> bool:
    """True when the connected SQLite file contains SAP-Daily-Sales-Automation schema tables."""
    def _check(c: sqlite3.Connection) -> bool:
        names = {
            r[0]
            for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                "AND name IN ('schema_metadata','cleaned_sales_current','v_sales_facts_active')"
            ).fetchall()
        }
        return {"schema_metadata", "cleaned_sales_current", "v_sales_facts_active"}.issubset(names)

    if conn is not None:
        return _check(conn)
    if config.DATABASE_PATH is None or not Path(config.DATABASE_PATH).exists():
        return False
    with get_readonly_connection() as ro_conn:
        return _check(ro_conn)


def _ensure_ti_migrations_table(conn: sqlite3.Connection, shared_mode: bool) -> str:
    """Use `ti_schema_migrations` in shared DBs to avoid colliding with SDSA's integer `schema_migrations`."""
    if shared_mode:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS ti_schema_migrations (
                   version TEXT PRIMARY KEY,
                   applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
               )"""
        )
        return "ti_schema_migrations"
    return "schema_migrations"


_MIGRATIONS = [
    ("002_v020_normalized_reconciliation", "002_v020_normalized_reconciliation.sql", "pre_v020", None, False),
    ("003_v021_import_integrity", "003_v021_import_integrity.sql", "pre_v021", None, False),
    ("004_v030_sales_analytics", "004_v030_sales_analytics.sql", "pre_v030", None, False),
    ("005_v031_cleaned_sales_analytics", "005_v031_cleaned_sales_analytics.sql", "pre_v031", None, False),
    ("006_v0311_remove_duplicate_cleaned_payload", "006_v0311_remove_duplicate_cleaned_payload.sql", "pre_v0311", "cleaned_sales_fact_lines", True),
    ("007_v0312_reconciliation_and_indexes", "007_v0312_reconciliation_and_indexes.sql", "pre_v0312", "invoice_shipping_reconciliation", False),
]


def _has_existing_data(conn) -> bool:
    """Check cheaply whether the database already holds user rows or legacy tables."""
    has_batches = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='source_batches'"
    ).fetchone()
    if has_batches and conn.execute("SELECT 1 FROM source_batches LIMIT 1").fetchone():
        return True
    user_tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name NOT IN ('schema_migrations','ti_schema_migrations')"
    ).fetchall()
    for (table_name,) in user_tables:
        if conn.execute(f'SELECT 1 FROM "{table_name}" LIMIT 1').fetchone():
            return True
    return False


def _online_backup(conn, db_path, backup_tag: str):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(f"{db_path.stem}_{backup_tag}_{stamp}{db_path.suffix}")
    backup_conn = sqlite3.connect(str(backup_path))
    try:
        conn.backup(backup_conn)
        backup_conn.commit()
    finally:
        backup_conn.close()
    return backup_path


def _preflight_disk_space(db_path, version: str):
    db_size = db_path.stat().st_size if db_path.exists() else 0
    free_bytes = shutil.disk_usage(db_path.parent).free
    required_bytes = int(db_size * 2.2)
    if db_size and free_bytes < required_bytes:
        raise RuntimeError(
            f"Insufficient free disk space for the {version} database migration. "
            f"Available: {free_bytes:,} bytes; recommended: {required_bytes:,} bytes. "
            "No schema changes were made. Free disk space and restart the application."
        )


def _preflight_reconciliation_duplicates(conn):
    dup_inv = conn.execute(
        """SELECT invoice_id, COUNT(*) AS n FROM invoice_shipping_reconciliation
           WHERE shipping_bill_id IS NULL GROUP BY invoice_id HAVING n > 1 LIMIT 1"""
    ).fetchone()
    if dup_inv:
        raise RuntimeError(
            f"Migration 007 stopped: duplicate unmatched reconciliation rows exist for invoice_id={dup_inv[0]} "
            f"({dup_inv[1]} rows). Review and deduplicate them before retrying; no schema changes were made."
        )
    dup_sb = conn.execute(
        """SELECT shipping_bill_id, COUNT(*) AS n FROM invoice_shipping_reconciliation
           WHERE invoice_id IS NULL GROUP BY shipping_bill_id HAVING n > 1 LIMIT 1"""
    ).fetchone()
    if dup_sb:
        raise RuntimeError(
            f"Migration 007 stopped: duplicate unmatched reconciliation rows exist for shipping_bill_id={dup_sb[0]} "
            f"({dup_sb[1]} rows). Review and deduplicate them before retrying; no schema changes were made."
        )


def _apply_migrations(conn, db_path):
    shared_mode = is_shared_hana_db(conn)
    mig_table = _ensure_ti_migrations_table(conn, shared_mode)
    has_mig_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (mig_table,)
    ).fetchone() is not None
    applied = {
        r[0] for r in conn.execute(f"SELECT version FROM {mig_table}")
    } if has_mig_table else set()
    has_data = _has_existing_data(conn)

    for version, filename, backup_tag, verify_table, vacuum in _MIGRATIONS:
        if version in applied:
            continue
        migration_file = config.PROJECT_DIR / "migrations" / filename
        if not migration_file.exists():
            continue
        conn.commit()
        if version == "007_v0312_reconciliation_and_indexes":
            _preflight_reconciliation_duplicates(conn)

        backup_path = None
        original_rows = original_raw_rows = None
        if verify_table:
            has_verify_table = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (verify_table,)
            ).fetchone() is not None
            if has_verify_table:
                if has_data:
                    _preflight_disk_space(db_path, version)
                original_rows = conn.execute(f'SELECT COUNT(*) FROM "{verify_table}"').fetchone()[0]
                original_raw_rows = conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0]
        if has_data:
            backup_path = _online_backup(conn, db_path, backup_tag)

        sql_text = migration_file.read_text(encoding="utf-8")
        if shared_mode:
            # Never insert TEXT migration versions into SDSA's INTEGER schema_migrations table.
            sql_text = _LEGACY_MIG_INSERT_RE.sub("", sql_text)
        conn.executescript(sql_text)
        if shared_mode:
            conn.execute(f"INSERT OR IGNORE INTO {mig_table}(version) VALUES (?)", (version,))
        conn.commit()
        applied.add(version)

        if verify_table and original_rows is not None:
            new_rows = conn.execute(f'SELECT COUNT(*) FROM "{verify_table}"').fetchone()[0]
            new_raw_rows = conn.execute("SELECT COUNT(*) FROM raw_source_rows").fetchone()[0]
            fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if (new_rows != original_rows or new_raw_rows != original_raw_rows
                    or fk_errors or integrity != "ok"):
                raise RuntimeError(
                    f"{version} migration verification failed. Pre-migration backup: {backup_path}. "
                    f"Do not delete it. {verify_table} rows: {original_rows:,} -> {new_rows:,}; "
                    f"raw rows: {original_raw_rows:,} -> {new_raw_rows:,}; "
                    f"integrity: {integrity}; foreign-key errors: {len(fk_errors)}."
                )
        if vacuum and has_data and original_rows:
            conn.execute("VACUUM")


def checkpoint_wal(mode: str = "PASSIVE") -> dict:
    """Checkpoint the SQLite WAL file safely (PASSIVE, FULL, RESTART, or TRUNCATE)."""
    allowed = {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}
    chosen = mode.upper()
    if chosen not in allowed:
        raise ValueError(f"Unsupported WAL checkpoint mode: {mode}")
    with get_connection() as conn:
        busy, log_frames, checkpointed = conn.execute(f"PRAGMA wal_checkpoint({chosen})").fetchone()
    return {
        "mode": chosen,
        "busy": int(busy),
        "log_frames": int(log_frames),
        "checkpointed_frames": int(checkpointed),
    }


def initialise_database():
    """Create/upgrade the schema safely, retrying transient SQLite lock errors."""
    if config.DATABASE_PATH is None:
        raise RuntimeError("Database folder has not been configured.")
    config.DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    last_error = None
    for attempt in range(INIT_RETRIES):
        conn = None
        try:
            conn = sqlite3.connect(
                str(config.DATABASE_PATH),
                timeout=SQLITE_TIMEOUT_SECONDS,
                check_same_thread=False,
            )
            conn.execute(f"PRAGMA busy_timeout = {SQLITE_BUSY_TIMEOUT_MS}")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            _apply_migrations(conn, config.DATABASE_PATH)
            conn.commit()
            return
        except sqlite3.OperationalError as exc:
            last_error = exc
            if "locked" not in str(exc).lower() or attempt == INIT_RETRIES - 1:
                raise
            time.sleep(min(0.25 * (2 ** attempt), 4.0))
        finally:
            if conn is not None:
                conn.close()
    if last_error:
        raise last_error
