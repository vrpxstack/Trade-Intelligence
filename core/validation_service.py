import json
from collections import Counter
from decimal import Decimal, InvalidOperation

from core.database import get_connection
from core.parsing_utils import parse_iso_date

SOURCE_FIELD_MAP = {
    "SAP Item-wise Sales": {
        "invoice": "Invoice No",
        "date": "Invoice Date",
        "currency": None,
        "amount": "Total Amount",
    },
    "SAP Export Sales": {
        "invoice": "Invoice No",
        "date": "Invoice Date",
        "currency": "Currency",
        "amount": "Invoice Value",
    },
    "EDIS Shipping Bills": {
        "invoice": "Invoice No",
        "date": "Shipping Bill Date",
        "currency": "Fob Currency Code",
        "amount": "Export Bill Value",
    },
    "IRM Report": {
        "invoice": None,
        "date": "Remittance Date",
        "currency": "Currency",
        "amount": "Amount",
    },
    "Utilization Report": {
        "invoice": "Invoice No",
        "date": "Realization Date",
        "currency": "Realized CurrencyCode",
        "amount": "Realized Amount",
    },
}

def _clean(value):
    if value is None:
        return ""
    return str(value).strip()


def _valid_date(value):
    value = _clean(value)
    if not value:
        return None
    return parse_iso_date(value) is not None


def _valid_amount(value):
    value = _clean(value)
    if not value:
        return None
    value = value.replace(",", "").replace("₹", "").replace("$", "").strip()
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    if value.endswith("-"):
        value = "-" + value[:-1].strip()
    try:
        number = Decimal(value)
        return number.is_finite()
    except (InvalidOperation, ValueError):
        return False


def validate_batch(batch_id):
    with get_connection() as conn:
        batch = conn.execute(
            "SELECT batch_id, source_type, file_name, row_count, status FROM source_batches WHERE batch_id=?",
            (batch_id,),
        ).fetchone()
        if batch is None:
            raise ValueError(f"Batch {batch_id} was not found.")

        if batch["status"] == "VOIDED":
            raise ValueError(f"Batch {batch_id} is voided and excluded from validation.")
        source = batch["source_type"]
        mapping = SOURCE_FIELD_MAP.get(source, {})
        rows_seen = 0
        missing_invoice = 0
        missing_date = 0
        invalid_date = 0
        missing_currency = 0
        missing_amount = 0
        invalid_amount = 0
        invoice_counts = Counter()
        currencies = Counter()
        issue_samples = []
        invoice_field = mapping.get("invoice")
        date_field = mapping.get("date")
        currency_field = mapping.get("currency")
        amount_field = mapping.get("amount")

        cursor = conn.execute(
            "SELECT source_row_number, payload_json FROM raw_source_rows WHERE batch_id=? ORDER BY source_row_number",
            (batch_id,),
        )
        for rec in cursor:
            rows_seen += 1
            try:
                payload = json.loads(rec["payload_json"])
            except (TypeError, json.JSONDecodeError):
                issue_samples.append({
                    "Source row": rec["source_row_number"],
                    "Issue": "Invalid stored JSON payload",
                    "Value": "",
                })
                continue

            inv = _clean(payload.get(invoice_field)) if invoice_field else ""
            dt = _clean(payload.get(date_field)) if date_field else ""
            cur = _clean(payload.get(currency_field)) if currency_field else ""
            amt = _clean(payload.get(amount_field)) if amount_field else ""

            if invoice_field:
                if not inv:
                    missing_invoice += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Missing {invoice_field}", "Value": ""})
                else:
                    invoice_counts[inv] += 1

            if date_field:
                if not dt:
                    missing_date += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Missing {date_field}", "Value": ""})
                elif _valid_date(dt) is False:
                    invalid_date += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Unrecognised {date_field}", "Value": dt})

            if currency_field:
                if not cur:
                    missing_currency += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Missing {currency_field}", "Value": ""})
                else:
                    currencies[cur] += 1

            if amount_field:
                if not amt:
                    missing_amount += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Missing {amount_field}", "Value": ""})
                elif _valid_amount(amt) is False:
                    invalid_amount += 1
                    if len(issue_samples) < 200:
                        issue_samples.append({"Source row": rec["source_row_number"], "Issue": f"Invalid {amount_field}", "Value": amt})

    repeated_invoice_rows = sum(n - 1 for n in invoice_counts.values() if n > 1)
    repeated_invoice_numbers = sum(1 for n in invoice_counts.values() if n > 1)
    # Repeated invoice rows are expected for SAP item-wise data; they are not
    # automatically classified as duplicate transactions.
    return {
        "batch_id": batch_id,
        "source_type": source,
        "file_name": batch["file_name"],
        "expected_rows": batch["row_count"],
        "scanned_rows": rows_seen,
        "unique_invoice_numbers": len(invoice_counts),
        "repeated_invoice_numbers": repeated_invoice_numbers,
        "repeated_invoice_rows": repeated_invoice_rows,
        "missing_invoice": missing_invoice,
        "missing_date": missing_date,
        "invalid_date": invalid_date,
        "missing_currency": missing_currency,
        "missing_amount": missing_amount,
        "invalid_amount": invalid_amount,
        "currencies": dict(currencies),
        "issue_samples": issue_samples,
        "invoice_field": invoice_field,
    }


def validate_all_batches():
    with get_connection() as conn:
        ids = [r["batch_id"] for r in conn.execute(
            "SELECT batch_id FROM source_batches WHERE status!='VOIDED' ORDER BY batch_id"
        )]
    return [validate_batch(batch_id) for batch_id in ids]
