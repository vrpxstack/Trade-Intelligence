"""Incremental, idempotent exact invoice-number reconciliation (DB-001)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import hashlib
import time
from core.database import get_connection


def _decimal(value):
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


def _fingerprint(status: str, match_method: str, value_difference: str | None, currency_match: int | None) -> str:
    raw = "\x1f".join([
        status or "",
        match_method or "",
        "" if value_difference is None else str(value_difference),
        "" if currency_match is None else str(int(currency_match)),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def reconcile_all():
    """Incrementally reconcile active invoices and shipping bills.

    Reviewed rows (`reviewed=1`) are never overwritten or deleted. Unreviewed rows
    are only inserted, updated, or deleted when their key or fingerprint changes,
    so unchanged rows retain their `reconciliation_id` and `updated_at`.
    """
    t0 = time.monotonic()
    results = {
        "matched": 0,
        "unmatched_invoice": 0,
        "unmatched_shipping_bill": 0,
        "value_mismatch": 0,
        "currency_mismatch": 0,
        "multiple_possible_matches": 0,
        "requires_manual_review": 0,
    }
    inserted = updated = deleted = unchanged = 0

    with get_connection() as conn:
        invoices = conn.execute(
            """SELECT i.* FROM invoice_master i
               JOIN source_batches b ON b.batch_id=i.source_batch_id
               WHERE b.status!='VOIDED' ORDER BY i.invoice_id"""
        ).fetchall()
        bills = conn.execute(
            """SELECT s.* FROM shipping_bill_records s
               JOIN source_batches b ON b.batch_id=s.source_batch_id
               WHERE b.status!='VOIDED' ORDER BY s.shipping_bill_id"""
        ).fetchall()

        invoice_by_no = {}
        bill_by_no = {}
        for inv in invoices:
            invoice_by_no.setdefault(inv["invoice_no_norm"], []).append(inv)
        for bill in bills:
            bill_by_no.setdefault(bill["invoice_no_norm"], []).append(bill)

        active_invoice_ids = {row["invoice_id"] for row in invoices}
        active_bill_ids = {row["shipping_bill_id"] for row in bills}

        reviewed_pairs = set()
        reviewed_linked_invoices = set()
        reviewed_linked_bills = set()
        reviewed_unmatched_invoices = set()
        reviewed_unmatched_bills = set()
        for row in conn.execute(
            "SELECT invoice_id,shipping_bill_id,status FROM invoice_shipping_reconciliation WHERE reviewed=1"
        ):
            inv_id, sb_id = row["invoice_id"], row["shipping_bill_id"]
            if inv_id in active_invoice_ids and sb_id is None:
                reviewed_unmatched_invoices.add(inv_id)
            elif inv_id is None and sb_id in active_bill_ids:
                reviewed_unmatched_bills.add(sb_id)
            elif inv_id in active_invoice_ids and sb_id in active_bill_ids:
                reviewed_pairs.add((inv_id, sb_id))
                reviewed_linked_invoices.add(inv_id)
                reviewed_linked_bills.add(sb_id)

        # Build the desired set of unreviewed (reviewed=0) rows keyed by (invoice_id, shipping_bill_id).
        desired: dict[tuple[int | None, int | None], tuple] = {}
        auto_matched_bill_ids = set()

        for inv in invoices:
            inv_id = inv["invoice_id"]
            matches = bill_by_no.get(inv["invoice_no_norm"], [])
            if not matches:
                if inv_id in reviewed_unmatched_invoices or inv_id in reviewed_linked_invoices:
                    continue
                status = "UNMATCHED_INVOICE"
                method = "INVOICE_NUMBER"
                fp = _fingerprint(status, method, None, None)
                desired[(inv_id, None)] = (inv_id, None, status, method, None, None, fp)
                results["unmatched_invoice"] += 1
                continue

            for bill in matches:
                sb_id = bill["shipping_bill_id"]
                auto_matched_bill_ids.add(sb_id)
                if (inv_id, sb_id) in reviewed_pairs:
                    continue
                inv_currency = str(inv["currency"] or "").strip().upper()
                bill_currency = str(bill["fob_currency_code"] or "").strip().upper()
                cur_match = int(bool(inv_currency and bill_currency and inv_currency == bill_currency))
                inv_value, bill_value = _decimal(inv["invoice_value"]), _decimal(bill["export_bill_value"])
                diff = (inv_value - bill_value) if inv_value is not None and bill_value is not None else None
                diff_str = str(diff) if diff is not None else None

                if len(invoice_by_no.get(inv["invoice_no_norm"], [])) > 1:
                    status = "MULTIPLE_POSSIBLE_MATCHES"
                elif not inv_currency or not bill_currency or inv_value is None or bill_value is None:
                    status = "REQUIRES_MANUAL_REVIEW"
                elif not cur_match:
                    status = "CURRENCY_MISMATCH"
                elif diff is not None and diff != 0:
                    status = "VALUE_MISMATCH"
                else:
                    status = "MATCHED"

                method = "EXACT_INVOICE_NUMBER"
                fp = _fingerprint(status, method, diff_str, cur_match)
                desired[(inv_id, sb_id)] = (inv_id, sb_id, status, method, diff_str, cur_match, fp)
                results[status.lower()] += 1

        linked_bill_ids = reviewed_linked_bills | auto_matched_bill_ids
        for bill in bills:
            sb_id = bill["shipping_bill_id"]
            if sb_id not in linked_bill_ids and sb_id not in reviewed_unmatched_bills:
                status = "UNMATCHED_SHIPPING_BILL"
                method = "INVOICE_NUMBER"
                fp = _fingerprint(status, method, None, None)
                desired[(None, sb_id)] = (None, sb_id, status, method, None, None, fp)
                results["unmatched_shipping_bill"] += 1

        # Diff against existing unreviewed rows.
        existing = {}
        for row in conn.execute(
            """SELECT reconciliation_id, invoice_id, shipping_bill_id, status, match_method,
                      value_difference, currency_match, record_fingerprint
               FROM invoice_shipping_reconciliation
               WHERE reviewed=0"""
        ):
            key = (row["invoice_id"], row["shipping_bill_id"])
            stored_fp = row["record_fingerprint"] or _fingerprint(
                row["status"], row["match_method"], row["value_difference"], row["currency_match"]
            )
            existing[key] = (row["reconciliation_id"], stored_fp, row["record_fingerprint"])

        delete_ids = [(rec_id,) for key, (rec_id, _fp, _raw_fp) in existing.items() if key not in desired]
        to_insert = [vals for key, vals in desired.items() if key not in existing]
        to_update = []
        for key, vals in desired.items():
            if key not in existing:
                continue
            rec_id, computed_fp, raw_fp = existing[key]
            new_fp = vals[6]
            if computed_fp != new_fp or raw_fp is None:
                # Only count as an updated row if the logical payload changed;
                # backfill missing record_fingerprint once cleanly.
                to_update.append((vals[2], vals[3], vals[4], vals[5], new_fp, rec_id))
                if computed_fp != new_fp:
                    updated += 1
                else:
                    unchanged += 1
            else:
                unchanged += 1

        if delete_ids:
            conn.executemany("DELETE FROM invoice_shipping_reconciliation WHERE reconciliation_id=?", delete_ids)
            deleted = len(delete_ids)
        if to_insert:
            conn.executemany(
                """INSERT INTO invoice_shipping_reconciliation
                   (invoice_id, shipping_bill_id, status, match_method, value_difference, currency_match, record_fingerprint)
                   VALUES (?,?,?,?,?,?,?)""",
                to_insert,
            )
            inserted = len(to_insert)
        if to_update:
            conn.executemany(
                """UPDATE invoice_shipping_reconciliation
                   SET status=?, match_method=?, value_difference=?, currency_match=?,
                       record_fingerprint=?, updated_at=CURRENT_TIMESTAMP
                   WHERE reconciliation_id=?""",
                to_update,
            )

    results["write_stats"] = {
        "inserted": inserted,
        "updated": updated,
        "deleted": deleted,
        "unchanged": unchanged,
        "elapsed_ms": round((time.monotonic() - t0) * 1000, 2),
    }
    return results


_ACTIVE_RECON_WHERE = """(r.invoice_id IS NULL OR ib.status != 'VOIDED')
  AND (r.shipping_bill_id IS NULL OR sb.status != 'VOIDED')"""

_ACTIVE_RECON_FROM = """FROM invoice_shipping_reconciliation r
LEFT JOIN invoice_master i ON i.invoice_id = r.invoice_id
LEFT JOIN source_batches ib ON ib.batch_id = i.source_batch_id
LEFT JOIN shipping_bill_records s ON s.shipping_bill_id = r.shipping_bill_id
LEFT JOIN source_batches sb ON sb.batch_id = s.source_batch_id"""


def get_reconciliation_statuses() -> list[str]:
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT DISTINCT r.status {_ACTIVE_RECON_FROM} WHERE {_ACTIVE_RECON_WHERE} ORDER BY r.status"
        ).fetchall()
    return [row[0] for row in rows]


def get_reconciliation_count(status: str | None = None) -> int:
    clauses = [_ACTIVE_RECON_WHERE]
    params = []
    if status and status != "All":
        clauses.append("r.status = ?")
        params.append(status)
    with get_connection() as conn:
        return conn.execute(
            f"SELECT COUNT(*) {_ACTIVE_RECON_FROM} WHERE {' AND '.join(clauses)}", params
        ).fetchone()[0]


def get_reconciliation_rows(status: str | None = None, limit: int = 250, offset: int = 0) -> list[dict]:
    clauses = [_ACTIVE_RECON_WHERE]
    params = []
    if status and status != "All":
        clauses.append("r.status = ?")
        params.append(status)
    sql = f"""SELECT COALESCE(i.invoice_no, s.invoice_no) AS [Invoice No],
        i.invoice_date AS [Invoice Date],
        i.party_name AS [Party],
        i.currency AS [Invoice Currency],
        i.invoice_value AS [Invoice Value],
        s.shipping_bill_no AS [Shipping Bill No],
        s.shipping_bill_date AS [Shipping Bill Date],
        s.fob_currency_code AS [FOB Currency],
        s.export_bill_value AS [Export Bill Value],
        r.status AS [Reconciliation Status],
        r.value_difference AS [Value Difference],
        r.reviewed AS [Reviewed]
        {_ACTIVE_RECON_FROM}
        WHERE {' AND '.join(clauses)}
        ORDER BY COALESCE(i.invoice_date, s.shipping_bill_date) DESC, COALESCE(i.invoice_no, s.invoice_no), s.shipping_bill_no
        LIMIT ? OFFSET ?"""
    with get_connection() as conn:
        rows = conn.execute(sql, params + [int(limit), int(offset)]).fetchall()
    return [dict(row) for row in rows]
