"""Fast analytical queries over SAP-Sales-Cleaner-backed SQLite facts (shared HANA DB or standalone DB)."""
from core.database import get_connection, get_readonly_connection, is_shared_hana_db
from core.normalization_service import normalize_sales_batch, normalize_all_sales_batches
from core.parsing_utils import escape_like_prefix


def _sales_context():
    """Return (shared_mode, read_conn_ctx) — uses read-only URI connections on shared HANA DBs."""
    shared = is_shared_hana_db()
    return shared, (get_readonly_connection if shared else get_connection)


def get_hana_sync_status() -> dict | None:
    """Return live SAP-Daily-Sales-Automation sync metadata when connected to a shared DB."""
    if not is_shared_hana_db():
        return None
    with get_readonly_connection() as conn:
        latest = conn.execute(
            """SELECT run_id, report_name, from_date, to_date, started_at, completed_at,
                      status, row_count, fy_label, is_full_fy, error_text
               FROM extraction_runs ORDER BY started_at DESC LIMIT 1"""
        ).fetchone()
        completed_runs = conn.execute(
            "SELECT COUNT(*) FROM extraction_runs WHERE status='COMPLETED'"
        ).fetchone()[0]
        state_counts = dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM cleaned_sales_current GROUP BY status"
            ).fetchall()
        )
        fy_rows = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT fy_label FROM cleaned_sales_current "
                "WHERE status='ACTIVE' AND fy_label IS NOT NULL ORDER BY fy_label DESC"
            ).fetchall()
        ]
        cxl_events = conn.execute(
            "SELECT COUNT(*) FROM cancellation_adjustments"
        ).fetchone()[0]
    return {
        "latest_run": dict(latest) if latest else None,
        "completed_runs": int(completed_runs or 0),
        "active_lines": int(state_counts.get("ACTIVE", 0)),
        "cancelled_lines": int(state_counts.get("CANCELLED", 0)),
        "fy_labels": fy_rows,
        "cancellation_events": int(cxl_events or 0),
    }


def get_cleaner_validation_review_rows(limit: int = 1000) -> list[dict]:
    """Fetch rows flagged 'Review' from the active validation table."""
    shared, read_conn = _sales_context()
    with read_conn() as conn:
        if shared:
            rows = conn.execute(
                """SELECT v.source_excel_row AS [Source Row], v.invoice_no AS [Invoice No],
                          v.party_code AS [Party Code], v.product_code AS [Product Code],
                          v.cgst_validation AS [CGST], v.sgst_validation AS [SGST],
                          v.igst_validation AS [IGST], v.validation_status AS [Status],
                          v.validation_details AS [Details], v.duplicate_invoice_item AS [Duplicate],
                          v.reconciliation_difference AS [Reconciliation Difference]
                   FROM cleaned_sales_validation_current v
                   JOIN cleaned_sales_current c ON c.doc_line_key=v.doc_line_key
                   WHERE c.status='ACTIVE' AND v.validation_status='Review'
                   ORDER BY v.invoice_date DESC, v.source_excel_row LIMIT ?""",
                (int(limit),),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT v.source_excel_row AS [Source Row], v.invoice_no AS [Invoice No],
                          v.party_code AS [Party Code], v.product_code AS [Product Code],
                          v.cgst_validation AS [CGST], v.sgst_validation AS [SGST],
                          v.igst_validation AS [IGST], v.validation_status AS [Status],
                          v.validation_details AS [Details], v.duplicate_invoice_item AS [Duplicate],
                          v.reconciliation_difference AS [Reconciliation Difference]
                   FROM cleaned_sales_validation v
                   JOIN source_batches b ON b.batch_id=v.source_batch_id
                   WHERE b.status!='VOIDED' AND v.validation_status='Review'
                   ORDER BY v.source_batch_id DESC, v.source_excel_row LIMIT ?""",
                (int(limit),),
            ).fetchall()
    return [dict(r) for r in rows]


def active_sales_count():
    shared, read_conn = _sales_context()
    with read_conn() as conn:
        if shared:
            return conn.execute("SELECT COUNT(*) FROM v_sales_facts_active").fetchone()[0]
        return conn.execute("""SELECT COUNT(*) FROM cleaned_sales_fact_lines f
            JOIN source_batches b ON b.batch_id=f.source_batch_id WHERE b.status!='VOIDED'""").fetchone()[0]


def get_sales_date_bounds():
    shared, read_conn = _sales_context()
    with read_conn() as conn:
        if shared:
            row = conn.execute(
                "SELECT MIN(invoice_date) AS min_date, MAX(invoice_date) AS max_date "
                "FROM v_sales_facts_active WHERE invoice_date IS NOT NULL"
            ).fetchone()
        else:
            row = conn.execute("""SELECT MIN(f.invoice_date) AS min_date, MAX(f.invoice_date) AS max_date
                FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id
                WHERE b.status!='VOIDED' AND f.invoice_date IS NOT NULL""").fetchone()
    return row["min_date"], row["max_date"]


def get_sales_filter_options():
    """Only return small, useful categorical lists; product/customer use text search."""
    fields = ("division", "branch", "product_family", "sale_type", "sale_nature", "sale_category")
    options = {}
    shared, read_conn = _sales_context()
    with read_conn() as conn:
        for field in fields:
            if shared:
                rows = conn.execute(
                    f"SELECT DISTINCT f.{field} AS v FROM v_sales_facts_active f "
                    f"WHERE f.{field} IS NOT NULL AND TRIM(f.{field})!='' "
                    f"ORDER BY f.{field} COLLATE NOCASE"
                ).fetchall()
            else:
                rows = conn.execute(
                    f"SELECT DISTINCT f.{field} AS v FROM cleaned_sales_fact_lines f "
                    "JOIN source_batches b ON b.batch_id=f.source_batch_id "
                    f"WHERE b.status!='VOIDED' AND f.{field} IS NOT NULL AND TRIM(f.{field})!='' "
                    f"ORDER BY f.{field} COLLATE NOCASE"
                ).fetchall()
            options[field] = [r["v"] for r in rows]
        has_sector_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sales_sector_mappings'"
        ).fetchone() is not None
        sectors = (
            conn.execute("SELECT DISTINCT sector_name FROM sales_sector_mappings ORDER BY sector_name COLLATE NOCASE").fetchall()
            if has_sector_tbl
            else []
        )
        options["sector"] = [r["sector_name"] for r in sectors]
        if "Unmapped" not in options["sector"]:
            options["sector"].append("Unmapped")
    return options


def _where(filters, *, shared: bool = False):
    clauses = ["1=1"] if shared else ["b.status!='VOIDED'"]
    params = []
    if filters.get("start_date"):
        clauses.append("f.invoice_date >= ?")
        params.append(str(filters["start_date"]))
    if filters.get("end_date"):
        clauses.append("f.invoice_date <= ?")
        params.append(str(filters["end_date"]))
    for field in ("division", "branch", "product_family", "sale_type", "sale_nature", "sale_category"):
        selected = filters.get(field) or []
        if selected:
            clauses.append(f"f.{field} IN ({','.join('?' for _ in selected)})")
            params.extend(selected)
    for filter_key, column in (("product_search", "product_code"), ("customer_search", "party_name"), ("invoice_search", "invoice_no")):
        value = str(filters.get(filter_key) or "").strip()
        if value:
            clauses.append(f"f.{column} LIKE ? ESCAPE '\\'")
            params.append(escape_like_prefix(value))
    if filters.get("sector"):
        clauses.append("COALESCE(cm.sector_name, pm.sector_name, 'Unmapped') IN (" + ",".join("?" for _ in filters["sector"]) + ")")
        params.extend(filters["sector"])
    return " AND ".join(clauses), params


_BASE_FROM = """FROM cleaned_sales_fact_lines f
JOIN source_batches b ON b.batch_id=f.source_batch_id
LEFT JOIN sales_sector_mappings cm ON cm.mapping_type='CUSTOMER' AND cm.mapping_key=f.party_name
LEFT JOIN sales_sector_mappings pm ON pm.mapping_type='PRODUCT' AND pm.mapping_key=f.product_code"""

_FAST_FROM = """FROM cleaned_sales_fact_lines f
JOIN source_batches b ON b.batch_id=f.source_batch_id"""


_SHARED_BASE_FROM = """FROM v_sales_facts_active f
LEFT JOIN sales_sector_mappings cm ON cm.mapping_type='CUSTOMER' AND cm.mapping_key=f.party_name
LEFT JOIN sales_sector_mappings pm ON pm.mapping_type='PRODUCT' AND pm.mapping_key=f.product_code"""

_SHARED_FAST_FROM = """FROM v_sales_facts_active f"""


def _from_clause(filters, include_sector: bool = False, *, shared: bool = False) -> str:
    """Skip sector-mapping LEFT JOINs when no sector filter or column is needed."""
    needs_sector = include_sector or bool(filters and filters.get("sector"))
    if shared:
        return _SHARED_BASE_FROM if needs_sector else _SHARED_FAST_FROM
    return _BASE_FROM if needs_sector else _FAST_FROM


def get_sales_explorer_meta():
    """Fetch Sales Explorer header counts and date bounds in a single connection."""
    shared, read_conn = _sales_context()
    if shared:
        with read_conn() as conn:
            bounds = conn.execute(
                "SELECT COUNT(*), MIN(invoice_date), MAX(invoice_date) FROM v_sales_facts_active"
            ).fetchone()
            total_lines, min_date, max_date = int(bounds[0] or 0), bounds[1], bounds[2]
            pending = conn.execute(
                """SELECT COUNT(*) FROM sales_documents_current s
                   LEFT JOIN cleaned_sales_current c ON c.doc_line_key=s.doc_line_key
                   WHERE s.status='ACTIVE' AND c.doc_line_key IS NULL"""
            ).fetchone()[0]
            active_batches = conn.execute(
                "SELECT COUNT(*) FROM extraction_runs WHERE status='COMPLETED'"
            ).fetchone()[0]
            review_rows = conn.execute(
                """SELECT COUNT(*) FROM cleaned_sales_validation_current v
                   JOIN cleaned_sales_current c ON c.doc_line_key=v.doc_line_key
                   WHERE c.status='ACTIVE' AND v.validation_status='Review'"""
            ).fetchone()[0]
            cancelled_rows = conn.execute(
                "SELECT COUNT(*) FROM cleaned_sales_current WHERE status='CANCELLED'"
            ).fetchone()[0]
        return {
            "mode": "shared_hana",
            "total_lines": total_lines,
            "min_date": min_date,
            "max_date": max_date,
            "pending_rows": int(pending or 0),
            "active_batches": int(active_batches or 0),
            "review_rows": int(review_rows or 0),
            "cancelled_rows": int(cancelled_rows or 0),
        }

    with read_conn() as conn:
        active_batches = conn.execute(
            """SELECT COUNT(*) FROM source_batches
               WHERE source_type='SAP Item-wise Sales' AND status!='VOIDED'"""
        ).fetchone()[0]
        bounds = conn.execute(
            """SELECT COUNT(*), MIN(f.invoice_date), MAX(f.invoice_date)
               FROM cleaned_sales_fact_lines f
               JOIN source_batches b ON b.batch_id=f.source_batch_id
               WHERE b.status!='VOIDED'"""
        ).fetchone()
        total_lines, min_date, max_date = int(bounds[0] or 0), bounds[1], bounds[2]
        if int(active_batches or 0) == 0:
            pending = 0
        else:
            pending = conn.execute(
                """SELECT COUNT(*) FROM raw_source_rows r
                   JOIN source_batches b ON b.batch_id=r.batch_id
                   WHERE b.source_type='SAP Item-wise Sales' AND b.status!='VOIDED'
                     AND NOT EXISTS (
                         SELECT 1 FROM cleaned_sales_fact_lines f
                         WHERE f.source_raw_row_id=r.raw_row_id
                     )"""
            ).fetchone()[0]
        review_rows = conn.execute(
            """SELECT COUNT(*) FROM cleaned_sales_validation v
               JOIN source_batches b ON b.batch_id=v.source_batch_id
               WHERE b.status!='VOIDED' AND v.validation_status='Review'"""
        ).fetchone()[0]
    return {
        "mode": "standalone",
        "total_lines": total_lines,
        "min_date": min_date,
        "max_date": max_date,
        "pending_rows": int(pending or 0),
        "active_batches": int(active_batches or 0),
        "review_rows": int(review_rows or 0),
        "cancelled_rows": 0,
    }


def get_sales_dashboard_bundle(filters, division_limit: int = 15):
    """Load summary KPIs, monthly trend, division split, and UOM quantities on one connection."""
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    value_expr = _value_expression(filters)
    with read_conn() as conn:
        summary = dict(conn.execute(
            f"""SELECT COUNT(*) AS line_count, COUNT(DISTINCT f.invoice_no) AS invoice_count,
                COUNT(DISTINCT f.party_name) AS customer_count, SUM(COALESCE(f.quantity,0)) AS quantity,
                SUM(COALESCE(f.line_amount,0)) AS sales_amount, SUM(COALESCE(f.total_amount,0)) AS total_amount
                {from_sql} WHERE {where}""",
            params,
        ).fetchone())
        monthly = [dict(r) for r in conn.execute(
            f"""SELECT substr(f.invoice_date,1,7) AS month,
                SUM(COALESCE({value_expr},0)) AS sales_value,
                COUNT(DISTINCT f.invoice_no) AS invoices
                {from_sql} WHERE {where} AND f.invoice_date IS NOT NULL
                GROUP BY substr(f.invoice_date,1,7) ORDER BY month""",
            params,
        ).fetchall()]
        divisions = [dict(r) for r in conn.execute(
            f"""SELECT COALESCE(NULLIF(TRIM(f.division),''),'(Blank)') AS dimension,
                SUM(COALESCE({value_expr},0)) AS sales_value,
                COUNT(DISTINCT f.invoice_no) AS invoices
                {from_sql} WHERE {where}
                GROUP BY COALESCE(NULLIF(TRIM(f.division),''),'(Blank)')
                ORDER BY sales_value DESC LIMIT ?""",
            params + [int(division_limit)],
        ).fetchall()]
        quantities = [dict(r) for r in conn.execute(
            f"""SELECT COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)') AS uom,
                SUM(COALESCE(f.quantity,0)) AS quantity, COUNT(*) AS item_lines
                {from_sql} WHERE {where}
                GROUP BY COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)')
                ORDER BY quantity DESC, uom""",
            params,
        ).fetchall()]
    return {
        "summary": summary,
        "monthly": monthly,
        "divisions": divisions,
        "quantities": quantities,
    }


def get_sales_summary(filters):
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    with read_conn() as conn:
        row = conn.execute(f"""SELECT COUNT(*) AS line_count, COUNT(DISTINCT f.invoice_no) AS invoice_count,
            COUNT(DISTINCT f.party_name) AS customer_count, SUM(COALESCE(f.quantity,0)) AS quantity,
            SUM(COALESCE(f.line_amount,0)) AS sales_amount, SUM(COALESCE(f.total_amount,0)) AS total_amount
            {from_sql} WHERE {where}""", params).fetchone()
    return dict(row)


def _value_expression(filters):
    return "f.total_amount" if filters.get("value_basis") == "Total Amount" else "f.line_amount"


def get_monthly_sales(filters):
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    value_expr = _value_expression(filters)
    with read_conn() as conn:
        rows = conn.execute(f"""SELECT substr(f.invoice_date,1,7) AS month,
            SUM(COALESCE({value_expr},0)) AS sales_value
            {from_sql} WHERE {where} AND f.invoice_date IS NOT NULL
            GROUP BY substr(f.invoice_date,1,7) ORDER BY month""", params).fetchall()
    return [dict(r) for r in rows]


def get_sales_breakdown(field, filters, limit=20):
    allowed = {"division", "branch", "product_code", "product_family", "party_name", "sale_type", "sale_nature", "sale_category"}
    if field not in allowed:
        raise ValueError("Unsupported breakdown field")
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    value_expr = _value_expression(filters)
    with read_conn() as conn:
        rows = conn.execute(f"""SELECT COALESCE(f.{field},'(Blank)') AS dimension,
            SUM(COALESCE({value_expr},0)) AS sales_value, COUNT(DISTINCT f.invoice_no) AS invoices
            {from_sql} WHERE {where} GROUP BY f.{field}
            ORDER BY sales_value DESC LIMIT ?""", params + [int(limit)]).fetchall()
    return [dict(r) for r in rows]


def get_sales_rows(filters, limit=500, offset=0):
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, include_sector=True, shared=shared)
    with read_conn() as conn:
        rows = conn.execute(f"""SELECT f.invoice_date AS [Invoice Date], f.invoice_no AS [Invoice No],
            f.party_code AS [Party Code], f.party_name AS [Customer], f.product_code AS [Product Code],
            f.product_family AS [Family], f.hsn_code AS [HSN], f.quantity AS [Quantity], f.uom AS [UOM],
            f.line_amount AS [Amount], f.cgst_amount AS [CGST], f.sgst_amount AS [SGST],
            f.igst_amount AS [IGST], f.total_amount AS [Total Amount], f.division AS [Division],
            f.branch AS [Branch], COALESCE(cm.sector_name,pm.sector_name,'Unmapped') AS [Sector],
            f.sale_classification AS [Sale Classification], f.sale_type AS [Sale Type],
            f.sale_nature AS [Sale Nature], f.sale_category AS [Sale Category],
            f.serial_batch_no AS [Serial / Batch No.], f.ar_credit_memo AS [AR Credit Memo]
            {from_sql} WHERE {where}
            ORDER BY f.invoice_date DESC, f.invoice_no, f.product_code LIMIT ? OFFSET ?""",
            params + [int(limit), int(offset)]).fetchall()
    return [dict(r) for r in rows]


def get_sales_row_count(filters):
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    with read_conn() as conn:
        return conn.execute(f"SELECT COUNT(*) {from_sql} WHERE {where}", params).fetchone()[0]


def save_sector_mapping(mapping_type, mapping_key, mapping_label, sector_name):
    import json
    mapping_type = str(mapping_type).upper()
    if mapping_type not in {"CUSTOMER", "PRODUCT"}:
        raise ValueError("Mapping type must be CUSTOMER or PRODUCT")
    mapping_key, sector_name = str(mapping_key or "").strip(), str(sector_name or "").strip()
    if not mapping_key or not sector_name:
        raise ValueError("Enter a customer/product key and sector")
    with get_connection() as conn:
        conn.execute("""INSERT INTO sales_sector_mappings(mapping_type,mapping_key,mapping_label,sector_name)
            VALUES(?,?,?,?) ON CONFLICT(mapping_type,mapping_key) DO UPDATE SET
            mapping_label=excluded.mapping_label,sector_name=excluded.sector_name,updated_at=CURRENT_TIMESTAMP""",
            (mapping_type, mapping_key, str(mapping_label or mapping_key).strip(), sector_name))
        conn.execute("INSERT INTO audit_events(entity_type,entity_id,action,reason,after_json) VALUES(?,?,?,?,?)",
            ("sales_sector_mapping", f"{mapping_type}:{mapping_key}", "UPSERT", "Sector mapping saved from Sales Explorer", json.dumps({"sector_name": sector_name})))


def get_sector_mappings():
    with get_connection() as conn:
        rows = conn.execute("SELECT mapping_id,mapping_type,mapping_key,mapping_label,sector_name FROM sales_sector_mappings ORDER BY sector_name,mapping_type,mapping_label").fetchall()
    return [dict(r) for r in rows]


def get_sales_quantity_by_uom(filters):
    """Quantity totals grouped by UOM; unlike units are never added together."""
    shared, read_conn = _sales_context()
    where, params = _where(filters, shared=shared)
    from_sql = _from_clause(filters, shared=shared)
    with read_conn() as conn:
        rows = conn.execute(f"""SELECT COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)') AS uom,
            SUM(COALESCE(f.quantity,0)) AS quantity, COUNT(*) AS item_lines
            {from_sql} WHERE {where}
            GROUP BY COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)')
            ORDER BY quantity DESC, uom""", params).fetchall()
    return [dict(r) for r in rows]


def get_sales_period_comparison(filters, selected_month, comparison_type="MoM"):
    """Compare selected month to previous month or same month in prior year."""
    from datetime import date, timedelta
    year, month = (int(x) for x in selected_month.split("-"))
    current_start = date(year, month, 1)
    current_end = (date(year + (month == 12), (month % 12) + 1, 1) - timedelta(days=1))
    if comparison_type == "YoY":
        prior_year, prior_month = year - 1, month
    else:
        prior_year, prior_month = (year - 1, 12) if month == 1 else (year, month - 1)
    prior_start = date(prior_year, prior_month, 1)
    prior_end = date(prior_year + (prior_month == 12), (prior_month % 12) + 1, 1) - timedelta(days=1)

    shared, read_conn = _sales_context()
    expr = _value_expression(filters)
    from_sql = _from_clause(filters, shared=shared)

    def read_period(conn, start, end):
        f = dict(filters, start_date=start.isoformat(), end_date=end.isoformat())
        where, params = _where(f, shared=shared)
        row = conn.execute(f"SELECT SUM(COALESCE({expr},0)) AS v {from_sql} WHERE {where}", params).fetchone()
        qrows = conn.execute(f"""SELECT COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)') AS uom,
            SUM(COALESCE(f.quantity,0)) AS quantity {from_sql} WHERE {where}
            GROUP BY COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)')""", params).fetchall()
        return float(row["v"] or 0), {r["uom"]: float(r["quantity"] or 0) for r in qrows}

    with read_conn() as conn:
        cv, cq = read_period(conn, current_start, current_end)
        pv, pq = read_period(conn, prior_start, prior_end)
    return {
        "current_period": current_start.strftime("%Y-%m"),
        "previous_period": prior_start.strftime("%Y-%m"),
        "sales_value": {"current": cv, "previous": pv, "change": cv-pv,
                        "change_pct": (cv-pv)/abs(pv)*100 if pv else None},
        "quantity_by_uom": [
            {"uom": u, "current": cq.get(u, 0), "previous": pq.get(u, 0),
             "change": cq.get(u, 0)-pq.get(u, 0),
             "change_pct": ((cq.get(u, 0)-pq.get(u, 0))/abs(pq.get(u, 0))*100 if pq.get(u, 0) else None)}
            for u in sorted(set(cq)|set(pq))
        ],
    }
