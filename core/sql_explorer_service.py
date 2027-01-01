"""Safe read-only SQL query execution, schema inspection, and starter templates."""
from __future__ import annotations

import re
import time
import pandas as pd

from core.database import get_readonly_connection, is_shared_hana_db

_ALLOWED_START_RE = re.compile(r"^(SELECT|WITH|EXPLAIN|PRAGMA)\b", re.IGNORECASE)
_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|VACUUM|REINDEX|BEGIN|COMMIT|ROLLBACK|SAVEPOINT|RELEASE)\b",
    re.IGNORECASE,
)


def _strip_sql_comments_and_strings(sql: str) -> str:
    """Remove comments and string literals before safety checks so legitimate text values pass."""
    out = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""
        if ch == "-" and nxt == "-":
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i += 2
            out.append(" ")
        elif ch == "'":
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append("''")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def validate_readonly_sql(sql: str) -> str:
    """Ensure the query is a single read-only SQL statement."""
    cleaned_raw = (sql or "").strip()
    if not cleaned_raw:
        raise ValueError("Enter a SQL SELECT query to run.")

    stripped = _strip_sql_comments_and_strings(cleaned_raw).strip()
    # Allow a single optional trailing semicolon.
    if stripped.endswith(";"):
        stripped = stripped[:-1].strip()
    if not stripped:
        raise ValueError("Enter a SQL SELECT query to run.")
    if ";" in stripped:
        raise ValueError("Only a single SQL statement can be executed at a time.")
    if not _ALLOWED_START_RE.match(stripped):
        raise ValueError("Only read-only SELECT, WITH, EXPLAIN, or PRAGMA statements are allowed.")
    match = _FORBIDDEN_KEYWORDS_RE.search(stripped)
    if match:
        raise ValueError(f"Keyword '{match.group(1).upper()}' is not allowed in the read-only SQL Explorer.")

    # Return original SQL without a stray trailing semicolon so fetchmany works cleanly.
    return cleaned_raw.rstrip().rstrip(";").strip()


def execute_readonly_query(sql: str, max_rows: int = 5000) -> dict:
    """Run a validated read-only query via URI `mode=ro` + `PRAGMA query_only = ON`."""
    safe_sql = validate_readonly_sql(sql)
    limit = max(1, min(int(max_rows), 250_000))
    t0 = time.monotonic()
    with get_readonly_connection() as conn:
        cursor = conn.execute(safe_sql)
        columns = [desc[0] for desc in (cursor.description or ())]
        if not columns:
            return {"df": pd.DataFrame(), "truncated": False, "elapsed_ms": 0.0, "row_count": 0}
        fetched = cursor.fetchmany(limit + 1)
    truncated = len(fetched) > limit
    rows = fetched[:limit]
    df = pd.DataFrame([tuple(r) for r in rows], columns=columns)
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    return {
        "df": df,
        "truncated": truncated,
        "elapsed_ms": elapsed_ms,
        "row_count": len(df),
    }


def list_database_objects() -> list[dict]:
    """List tables and views with column metadata for the SQL Explorer schema browser."""
    with get_readonly_connection() as conn:
        objs = conn.execute(
            """SELECT name, type FROM sqlite_master
               WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'
               ORDER BY CASE type WHEN 'view' THEN 0 ELSE 1 END, name"""
        ).fetchall()
        catalog = []
        for obj in objs:
            name, obj_type = obj["name"], obj["type"]
            cols = [
                {"name": c[1], "type": c[2] or "ANY"}
                for c in conn.execute(f'PRAGMA table_info("{name}")').fetchall()
            ]
            catalog.append({"name": name, "type": obj_type, "columns": cols})
    return catalog


def get_starter_templates(shared_mode: bool | None = None) -> dict[str, str]:
    """Ready-to-run SQL templates tailored to shared HANA DB or standalone DB."""
    if shared_mode is None:
        shared_mode = is_shared_hana_db()

    sales_src = "v_sales_facts_active" if shared_mode else "cleaned_sales_fact_lines"
    join_active = (
        ""
        if shared_mode
        else "JOIN source_batches b ON b.batch_id = f.source_batch_id\nWHERE b.status != 'VOIDED'"
    )
    where_sales = "WHERE f.invoice_date IS NOT NULL" if shared_mode else "WHERE b.status != 'VOIDED' AND f.invoice_date IS NOT NULL"
    val_src = "cleaned_sales_validation_current" if shared_mode else "cleaned_sales_validation"
    templates = {
        "Monthly Sales by Division": (
            f"SELECT substr(f.invoice_date, 1, 7) AS Month,\n"
            f"       COALESCE(f.division, '(Blank)') AS Division,\n"
            f"       COUNT(DISTINCT f.invoice_no) AS Invoices,\n"
            f"       ROUND(SUM(COALESCE(f.line_amount, 0)), 2) AS Amount,\n"
            f"       ROUND(SUM(COALESCE(f.total_amount, 0)), 2) AS [Total Amount]\n"
            f"FROM {sales_src} f\n"
            f"{'' if shared_mode else 'JOIN source_batches b ON b.batch_id = f.source_batch_id\n'}"
            f"{where_sales}\n"
            f"GROUP BY substr(f.invoice_date, 1, 7), f.division\n"
            f"ORDER BY Month DESC, [Total Amount] DESC"
        ),
        "Top 25 Customers": (
            f"SELECT f.party_code AS [Party Code],\n"
            f"       f.party_name AS Customer,\n"
            f"       f.sale_type AS [Sale Type],\n"
            f"       COUNT(DISTINCT f.invoice_no) AS Invoices,\n"
            f"       ROUND(SUM(COALESCE(f.line_amount, 0)), 2) AS Amount,\n"
            f"       ROUND(SUM(COALESCE(f.total_amount, 0)), 2) AS [Total Amount]\n"
            f"FROM {sales_src} f\n"
            f"{join_active}\n"
            f"GROUP BY f.party_code, f.party_name, f.sale_type\n"
            f"ORDER BY [Total Amount] DESC\n"
            f"LIMIT 25"
        ),
        "Sample & Inter-Branch Summary": (
            f"SELECT substr(f.invoice_date, 1, 7) AS Month,\n"
            f"       f.sale_classification AS Classification,\n"
            f"       f.sale_type AS [Sale Type],\n"
            f"       f.sale_nature AS [Sale Nature],\n"
            f"       f.sale_category AS [Sale Category],\n"
            f"       COUNT(*) AS Lines,\n"
            f"       ROUND(SUM(COALESCE(f.total_amount, 0)), 2) AS [Total Amount]\n"
            f"FROM {sales_src} f\n"
            f"{'' if shared_mode else 'JOIN source_batches b ON b.batch_id = f.source_batch_id\n'}"
            f"{where_sales}\n"
            f"GROUP BY Month, Classification, [Sale Type], [Sale Nature], [Sale Category]\n"
            f"ORDER BY Month DESC, [Total Amount] DESC"
        ),
        "Validation Review Exceptions": (
            f"SELECT invoice_date AS [Invoice Date],\n"
            f"       invoice_no AS [Invoice No],\n"
            f"       party_code AS [Party Code],\n"
            f"       product_code AS [Product Code],\n"
            f"       validation_status AS Status,\n"
            f"       validation_details AS Details,\n"
            f"       duplicate_invoice_item AS Duplicate,\n"
            f"       reconciliation_difference AS [Reconciliation Difference]\n"
            f"FROM {val_src}\n"
            f"WHERE validation_status = 'Review'\n"
            f"ORDER BY invoice_date DESC\n"
            f"LIMIT 500"
        ),
    }
    if shared_mode:
        templates["Cancelled SAP Invoices (Audit)"] = (
            "SELECT doc_line_key, fy_label AS [FY], invoice_date AS [Invoice Date],\n"
            "       invoice_no AS [Invoice No], party_name AS Customer,\n"
            "       product_code AS [Product Code], total_amount AS [Total Amount],\n"
            "       cancelled_at AS [Cancelled At]\n"
            "FROM cleaned_sales_current\n"
            "WHERE status = 'CANCELLED'\n"
            "ORDER BY cancelled_at DESC"
        )
        templates["HANA Extraction Run History"] = (
            "SELECT run_id, from_date AS [From Date], to_date AS [To Date],\n"
            "       fy_label AS FY, is_full_fy AS [Full FY], status AS Status,\n"
            "       row_count AS Rows, completed_at AS [Completed At], error_text AS Error\n"
            "FROM extraction_runs\n"
            "ORDER BY started_at DESC\n"
            "LIMIT 50"
        )
    templates["Unmatched Export Invoices / Shipping Bills"] = (
        "SELECT COALESCE(i.invoice_no, s.invoice_no) AS [Invoice No],\n"
        "       i.party_name AS Party,\n"
        "       i.currency AS [Invoice Currency],\n"
        "       i.invoice_value AS [Invoice Value],\n"
        "       s.shipping_bill_no AS [Shipping Bill No],\n"
        "       s.fob_currency_code AS [FOB Currency],\n"
        "       s.export_bill_value AS [Export Bill Value],\n"
        "       r.status AS Status,\n"
        "       r.value_difference AS [Value Difference]\n"
        "FROM invoice_shipping_reconciliation r\n"
        "LEFT JOIN invoice_master i ON i.invoice_id = r.invoice_id\n"
        "LEFT JOIN shipping_bill_records s ON s.shipping_bill_id = r.shipping_bill_id\n"
        "WHERE r.status != 'MATCHED'\n"
        "ORDER BY r.status, [Invoice No]\n"
        "LIMIT 500"
    )
    return templates
