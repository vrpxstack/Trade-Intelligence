"""Fast analytical queries over SAP-Sales-Cleaner-backed SQLite facts."""
from core.database import get_connection
from core.normalization_service import normalize_sales_batch, normalize_all_sales_batches
from core.parsing_utils import escape_like_prefix


def active_sales_count():
    with get_connection() as conn:
        return conn.execute("""SELECT COUNT(*) FROM cleaned_sales_fact_lines f
            JOIN source_batches b ON b.batch_id=f.source_batch_id WHERE b.status!='VOIDED'""").fetchone()[0]


def get_sales_date_bounds():
    with get_connection() as conn:
        row = conn.execute("""SELECT MIN(f.invoice_date) AS min_date, MAX(f.invoice_date) AS max_date
            FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id
            WHERE b.status!='VOIDED' AND f.invoice_date IS NOT NULL""").fetchone()
    return row["min_date"], row["max_date"]


def get_sales_filter_options():
    """Only return small, useful categorical lists; product/customer use text search."""
    fields = ("division", "branch", "product_family", "sale_type", "sale_nature", "sale_category")
    options = {}
    with get_connection() as conn:
        for field in fields:
            rows = conn.execute(
                f"SELECT DISTINCT f.{field} AS v FROM cleaned_sales_fact_lines f "
                "JOIN source_batches b ON b.batch_id=f.source_batch_id "
                f"WHERE b.status!='VOIDED' AND f.{field} IS NOT NULL AND TRIM(f.{field})!='' "
                f"ORDER BY f.{field} COLLATE NOCASE"
            ).fetchall()
            options[field] = [r["v"] for r in rows]
        sectors = conn.execute("SELECT DISTINCT sector_name FROM sales_sector_mappings ORDER BY sector_name COLLATE NOCASE").fetchall()
        options["sector"] = [r["sector_name"] for r in sectors]
        if "Unmapped" not in options["sector"]:
            options["sector"].append("Unmapped")
    return options


def _where(filters):
    clauses = ["b.status!='VOIDED'"]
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


def _from_clause(filters, include_sector: bool = False) -> str:
    """Skip sector-mapping LEFT JOINs when no sector filter or column is needed."""
    if include_sector or (filters and filters.get("sector")):
        return _BASE_FROM
    return _FAST_FROM


def get_sales_explorer_meta():
    """Fetch Sales Explorer header counts and date bounds in a single connection."""
    with get_connection() as conn:
        active_batches, expected_rows = conn.execute(
            """SELECT COUNT(*), COALESCE(SUM(row_count), 0)
               FROM source_batches
               WHERE source_type='SAP Item-wise Sales' AND status!='VOIDED'"""
        ).fetchone()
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
        "total_lines": total_lines,
        "min_date": min_date,
        "max_date": max_date,
        "pending_rows": int(pending or 0),
        "active_batches": int(active_batches or 0),
        "expected_rows": int(expected_rows or 0),
        "review_rows": int(review_rows or 0),
    }


def get_sales_dashboard_bundle(filters, division_limit: int = 15):
    """Load summary KPIs, monthly trend, division split, and UOM quantities on one connection."""
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    value_expr = _value_expression(filters)
    with get_connection() as conn:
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
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    with get_connection() as conn:
        row = conn.execute(f"""SELECT COUNT(*) AS line_count, COUNT(DISTINCT f.invoice_no) AS invoice_count,
            COUNT(DISTINCT f.party_name) AS customer_count, SUM(COALESCE(f.quantity,0)) AS quantity,
            SUM(COALESCE(f.line_amount,0)) AS sales_amount, SUM(COALESCE(f.total_amount,0)) AS total_amount
            {from_sql} WHERE {where}""", params).fetchone()
    return dict(row)


def _value_expression(filters):
    return "f.total_amount" if filters.get("value_basis") == "Total Amount" else "f.line_amount"


def get_monthly_sales(filters):
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    value_expr = _value_expression(filters)
    with get_connection() as conn:
        rows = conn.execute(f"""SELECT substr(f.invoice_date,1,7) AS month,
            SUM(COALESCE({value_expr},0)) AS sales_value
            {from_sql} WHERE {where} AND f.invoice_date IS NOT NULL
            GROUP BY substr(f.invoice_date,1,7) ORDER BY month""", params).fetchall()
    return [dict(r) for r in rows]


def get_sales_breakdown(field, filters, limit=20):
    allowed = {"division", "branch", "product_code", "product_family", "party_name", "sale_type", "sale_nature", "sale_category"}
    if field not in allowed:
        raise ValueError("Unsupported breakdown field")
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    value_expr = _value_expression(filters)
    with get_connection() as conn:
        rows = conn.execute(f"""SELECT COALESCE(f.{field},'(Blank)') AS dimension,
            SUM(COALESCE({value_expr},0)) AS sales_value, COUNT(DISTINCT f.invoice_no) AS invoices
            {from_sql} WHERE {where} GROUP BY f.{field}
            ORDER BY sales_value DESC LIMIT ?""", params + [int(limit)]).fetchall()
    return [dict(r) for r in rows]


def get_sales_rows(filters, limit=500, offset=0):
    where, params = _where(filters)
    with get_connection() as conn:
        rows = conn.execute(f"""SELECT f.invoice_date AS [Invoice Date], f.invoice_no AS [Invoice No],
            f.party_code AS [Party Code], f.party_name AS [Customer], f.product_code AS [Product Code],
            f.product_family AS [Family], f.hsn_code AS [HSN], f.quantity AS [Quantity], f.uom AS [UOM],
            f.line_amount AS [Amount], f.cgst_amount AS [CGST], f.sgst_amount AS [SGST],
            f.igst_amount AS [IGST], f.total_amount AS [Total Amount], f.division AS [Division],
            f.branch AS [Branch], COALESCE(cm.sector_name,pm.sector_name,'Unmapped') AS [Sector],
            f.sale_classification AS [Sale Classification], f.sale_type AS [Sale Type],
            f.sale_nature AS [Sale Nature], f.sale_category AS [Sale Category],
            f.serial_batch_no AS [Serial / Batch No.], f.ar_credit_memo AS [AR Credit Memo]
            {_BASE_FROM} WHERE {where}
            ORDER BY f.invoice_date DESC, f.invoice_no, f.product_code LIMIT ? OFFSET ?""",
            params + [int(limit), int(offset)]).fetchall()
    return [dict(r) for r in rows]


def get_sales_row_count(filters):
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    with get_connection() as conn:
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
    where, params = _where(filters)
    from_sql = _from_clause(filters)
    with get_connection() as conn:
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

    expr = _value_expression(filters)
    from_sql = _from_clause(filters)

    def read_period(conn, start, end):
        f = dict(filters, start_date=start.isoformat(), end_date=end.isoformat())
        where, params = _where(f)
        row = conn.execute(f"SELECT SUM(COALESCE({expr},0)) AS v {from_sql} WHERE {where}", params).fetchone()
        qrows = conn.execute(f"""SELECT COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)') AS uom,
            SUM(COALESCE(f.quantity,0)) AS quantity {from_sql} WHERE {where}
            GROUP BY COALESCE(NULLIF(TRIM(f.uom),''),'(UOM not specified)')""", params).fetchall()
        return float(row["v"] or 0), {r["uom"]: float(r["quantity"] or 0) for r in qrows}

    with get_connection() as conn:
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
