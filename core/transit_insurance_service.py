"""Month-wise transit insurance sales summaries from cleaner-backed SQLite facts."""
from core.database import get_connection, get_readonly_connection, is_shared_hana_db


def get_transit_monthly_sales(start_date=None, end_date=None, division=None, branch=None):
    clauses = ["b.status != 'VOIDED'", "f.invoice_date IS NOT NULL", "COALESCE(f.sale_category, '') NOT IN ('Bank Charges', 'Marketing')"]
    params = []
    if start_date:
        clauses.append("f.invoice_date >= ?"); params.append(str(start_date))
    if end_date:
        clauses.append("f.invoice_date <= ?"); params.append(str(end_date))
    if division:
        clauses.append("f.division IN (" + ",".join("?" for _ in division) + ")"); params.extend(division)
    if branch:
        clauses.append("f.branch IN (" + ",".join("?" for _ in branch) + ")"); params.extend(branch)
    where = " AND ".join(clauses)
    # Sale Nature is deliberately not filtered: Sample sales are included.
    # Inter-branch rows are identified by the cleaner's Sale Classification.
    sql = f"""SELECT substr(f.invoice_date,1,7) AS month,
        SUM(COALESCE(f.line_amount,0)) AS amount_ex_gst,
        SUM(COALESCE(f.total_amount,0)) AS total_amount_inc_gst,
        COUNT(DISTINCT f.invoice_no) AS invoice_count, COUNT(*) AS line_count
        FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id
        WHERE {where} AND {{category_clause}}
        GROUP BY substr(f.invoice_date,1,7) ORDER BY month"""
    categories = {
        "domestic": "f.sale_type='Domestic' AND COALESCE(f.sale_classification,'')!='Inter-Branch Sale'",
        "export": "f.sale_type='Export'",
        "inter_branch": "f.sale_classification='Inter-Branch Sale'",
    }
    result = {}
    with get_connection() as conn:
        for key, category_clause in categories.items():
            rows = conn.execute(sql.format(category_clause=category_clause), params).fetchall()
            result[key] = [dict(row) for row in rows]
    return result


def get_transit_monthly_sales_fast(start_date=None, end_date=None, division=None, branch=None):
    """Single-scan conditional aggregation producing identical domestic/export/inter_branch series."""
    shared = is_shared_hana_db()
    read_conn = get_readonly_connection if shared else get_connection
    clauses = [
        "f.invoice_date IS NOT NULL",
        "COALESCE(f.sale_category, '') NOT IN ('Bank Charges', 'Marketing')",
    ]
    if not shared:
        clauses.insert(0, "b.status != 'VOIDED'")
    params = []
    if start_date:
        clauses.append("f.invoice_date >= ?"); params.append(str(start_date))
    if end_date:
        clauses.append("f.invoice_date <= ?"); params.append(str(end_date))
    if division:
        clauses.append("f.division IN (" + ",".join("?" for _ in division) + ")"); params.extend(division)
    if branch:
        clauses.append("f.branch IN (" + ",".join("?" for _ in branch) + ")"); params.extend(branch)
    where = " AND ".join(clauses)
    from_sql = (
        "FROM v_sales_facts_active f"
        if shared
        else "FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id"
    )

    dom = "(f.sale_type='Domestic' AND COALESCE(f.sale_classification,'')!='Inter-Branch Sale')"
    exp = "(f.sale_type='Export')"
    ib = "(f.sale_classification='Inter-Branch Sale')"

    # Sample sales remain intentionally included (sale_nature is not filtered).
    sql = f"""SELECT substr(f.invoice_date,1,7) AS month,
        SUM(CASE WHEN {dom} THEN COALESCE(f.line_amount,0) ELSE 0 END) AS dom_ex,
        SUM(CASE WHEN {dom} THEN COALESCE(f.total_amount,0) ELSE 0 END) AS dom_inc,
        COUNT(DISTINCT CASE WHEN {dom} THEN f.invoice_no END) AS dom_inv,
        SUM(CASE WHEN {dom} THEN 1 ELSE 0 END) AS dom_lines,
        SUM(CASE WHEN {exp} THEN COALESCE(f.line_amount,0) ELSE 0 END) AS exp_ex,
        SUM(CASE WHEN {exp} THEN COALESCE(f.total_amount,0) ELSE 0 END) AS exp_inc,
        COUNT(DISTINCT CASE WHEN {exp} THEN f.invoice_no END) AS exp_inv,
        SUM(CASE WHEN {exp} THEN 1 ELSE 0 END) AS exp_lines,
        SUM(CASE WHEN {ib} THEN COALESCE(f.line_amount,0) ELSE 0 END) AS ib_ex,
        SUM(CASE WHEN {ib} THEN COALESCE(f.total_amount,0) ELSE 0 END) AS ib_inc,
        COUNT(DISTINCT CASE WHEN {ib} THEN f.invoice_no END) AS ib_inv,
        SUM(CASE WHEN {ib} THEN 1 ELSE 0 END) AS ib_lines
        {from_sql}
        WHERE {where}
        GROUP BY substr(f.invoice_date,1,7) ORDER BY month"""

    result = {"domestic": [], "export": [], "inter_branch": []}
    with read_conn() as conn:
        for row in conn.execute(sql, params).fetchall():
            month = row["month"]
            if row["dom_lines"]:
                result["domestic"].append({
                    "month": month,
                    "amount_ex_gst": row["dom_ex"],
                    "total_amount_inc_gst": row["dom_inc"],
                    "invoice_count": row["dom_inv"],
                    "line_count": row["dom_lines"],
                })
            if row["exp_lines"]:
                result["export"].append({
                    "month": month,
                    "amount_ex_gst": row["exp_ex"],
                    "total_amount_inc_gst": row["exp_inc"],
                    "invoice_count": row["exp_inv"],
                    "line_count": row["exp_lines"],
                })
            if row["ib_lines"]:
                result["inter_branch"].append({
                    "month": month,
                    "amount_ex_gst": row["ib_ex"],
                    "total_amount_inc_gst": row["ib_inc"],
                    "invoice_count": row["ib_inv"],
                    "line_count": row["ib_lines"],
                })
    return result


def get_transit_meta():
    """Return active row count, date bounds, and division/branch filters on one connection."""
    shared = is_shared_hana_db()
    read_conn = get_readonly_connection if shared else get_connection
    from_sql = (
        "FROM v_sales_facts_active f"
        if shared
        else "FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id"
    )
    base_where = "1=1" if shared else "b.status!='VOIDED'"
    with read_conn() as conn:
        summary = conn.execute(
            f"SELECT COUNT(*), MIN(f.invoice_date), MAX(f.invoice_date) {from_sql} WHERE {base_where}"
        ).fetchone()
        count, min_date, max_date = int(summary[0] or 0), summary[1], summary[2]
        options = {"division": [], "branch": []}
        if count:
            for field in ("division", "branch"):
                rows = conn.execute(
                    f"""SELECT DISTINCT f.{field} AS value {from_sql}
                        WHERE {base_where} AND f.{field} IS NOT NULL AND TRIM(f.{field})!=''
                        ORDER BY f.{field} COLLATE NOCASE"""
                ).fetchall()
                options[field] = [r["value"] for r in rows]
    return {
        "count": count,
        "min_date": min_date,
        "max_date": max_date,
        "division": options["division"],
        "branch": options["branch"],
    }


def get_transit_filter_options():
    result = {}
    with get_connection() as conn:
        for field in ("division", "branch"):
            rows = conn.execute(f"""SELECT DISTINCT f.{field} AS value
                FROM cleaned_sales_fact_lines f JOIN source_batches b ON b.batch_id=f.source_batch_id
                WHERE b.status!='VOIDED' AND f.{field} IS NOT NULL AND TRIM(f.{field})!=''
                ORDER BY f.{field} COLLATE NOCASE""").fetchall()
            result[field] = [r["value"] for r in rows]
    return result
