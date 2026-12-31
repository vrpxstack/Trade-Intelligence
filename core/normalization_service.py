"""Cleaner-first normalization for SAP Item-wise Sales."""
import json
import re
from decimal import Decimal, InvalidOperation
import pandas as pd

from core.database import get_connection
from core.parsing_utils import db_value as _db_value, parse_iso_date as normalize_date
from cleaner.sap_sales_cleaner import clean_dataframe, SAP_CLEANER_VERSION
from cleaner.profile import load_cleaner_profile


def normalize_sales_batch(batch_id, force=False):
    """Run the SAP Sales Cleaner on a complete raw batch, then persist clean + validation rows.

    Raw source rows are never changed. Derived rows are rebuilt only when explicitly
    forced or when the cleaner version differs from the one already stored.
    """
    with get_connection() as conn:
        batch = conn.execute(
            "SELECT source_type,status FROM source_batches WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if not batch:
            raise ValueError(f"Batch {batch_id} not found")
        if batch["status"] == "VOIDED":
            raise ValueError("A voided batch cannot be normalized")
        if batch["source_type"] != "SAP Item-wise Sales":
            raise ValueError("Only SAP Item-wise Sales batches can be cleaned into the sales analytics table")

        raw_rows = conn.execute(
            "SELECT raw_row_id,source_row_number,payload_json FROM raw_source_rows WHERE batch_id=? ORDER BY source_row_number",
            (batch_id,),
        ).fetchall()
        rows_seen = len(raw_rows)
        if not rows_seen:
            return {"batch_id": batch_id, "rows_seen": 0, "rows_normalized": 0, "rows_review": 0, "already_current": True}

        existing = conn.execute(
            "SELECT COUNT(*) AS n, MIN(cleaner_version) AS version, MAX(cleaner_version) AS max_version FROM cleaned_sales_fact_lines WHERE source_batch_id=?",
            (batch_id,),
        ).fetchone()
        if not force and existing["n"] == rows_seen and existing["version"] == SAP_CLEANER_VERSION and existing["max_version"] == SAP_CLEANER_VERSION:
            return {"batch_id": batch_id, "rows_seen": rows_seen, "rows_normalized": existing["n"], "rows_review": conn.execute("SELECT COUNT(*) FROM cleaned_sales_validation WHERE source_batch_id=? AND validation_status='Review'", (batch_id,)).fetchone()[0], "already_current": True}

        source_records = [json.loads(r["payload_json"]) for r in raw_rows]
        source_df = pd.DataFrame(source_records)
        cleaner_profile = load_cleaner_profile()
        cleaned, validation = clean_dataframe(source_df, cleaner_profile)

        # Replace only derived rows for this batch. Raw source rows and v0.3.0
        # analytics rows are deliberately untouched.
        conn.execute("DELETE FROM cleaned_sales_validation WHERE source_batch_id=?", (batch_id,))
        conn.execute("DELETE FROM cleaned_sales_fact_lines WHERE source_batch_id=?", (batch_id,))

        fact_columns = [
            "source_raw_row_id", "source_batch_id", "document_type", "party_code", "party_name",
            "sale_classification", "branch", "invoice_no", "sale_type", "sale_nature", "sale_category",
            "invoice_date", "invoice_month", "product_code", "product_family", "hsn_code", "serial_batch_no",
            "quantity", "uom", "line_amount", "cgst_amount", "cgst_rate", "sgst_amount", "sgst_rate",
            "igst_amount", "igst_rate", "total_gst_rate", "total_amount", "division", "ar_credit_memo",
            "cleaner_version",
        ]
        fact_source_columns = [
            "Document Type", "Party Code", "Party Name", "Sale Classification", "Branch", "Invoice No",
            "Sale Type", "Sale Nature", "Sale Category", "Invoice Date", "Invoice Month", "Code", "Family",
            "HSNcode", "Serial/Batch No.", "Quantity", "UOM", "Amount", "CGSTAmt", "CGSTRate",
            "SGSTAmt", "SGSTRate", "IGSTAmt", "IGSTRate", "Total GST Rate", "Total Amount", "Division",
            "AR Credit Memo No & dt",
        ]
        fact_values = []
        for idx, (_, record) in enumerate(cleaned.iterrows()):
            values = [raw_rows[idx]["raw_row_id"], batch_id]
            values.extend(_db_value(record.get(col)) for col in fact_source_columns)
            values.append(SAP_CLEANER_VERSION)
            fact_values.append(values)

        placeholders = ",".join("?" for _ in fact_columns)
        conn.executemany(
            f"INSERT INTO cleaned_sales_fact_lines ({','.join(fact_columns)}) VALUES ({placeholders})",
            fact_values,
        )

        validation_columns = [
            "source_raw_row_id", "source_batch_id", "source_excel_row", "invoice_no", "invoice_date",
            "party_code", "product_code", "serial_batch_no", "cgst_validation", "sgst_validation",
            "igst_validation", "validation_status", "validation_details", "duplicate_invoice_item",
            "reconciliation_difference", "original_cgst_rate", "original_sgst_rate", "original_igst_rate", "cleaner_version",
        ]
        validation_source_columns = [
            "Source Excel Row", "Invoice No", "Invoice Date", "Party Code", "Code", "Serial/Batch No.",
            "CGST Validation", "SGST Validation", "IGST Validation", "Validation Status",
            "Validation Details", "Duplicate Invoice/Item", "Reconciliation Difference",
            "Original CGSTRate", "Original SGSTRate", "Original IGSTRate",
        ]
        validation_values = []
        for idx, (_, record) in enumerate(validation.iterrows()):
            vals = [raw_rows[idx]["raw_row_id"], batch_id]
            vals.extend(_db_value(record.get(col)) for col in validation_source_columns)
            vals.append(SAP_CLEANER_VERSION)
            validation_values.append(vals)
        v_placeholders = ",".join("?" for _ in validation_columns)
        conn.executemany(
            f"INSERT INTO cleaned_sales_validation ({','.join(validation_columns)}) VALUES ({v_placeholders})",
            validation_values,
        )

        review_count = int((validation["Validation Status"] == "Review").sum())
        details = {
            "cleaner_version": SAP_CLEANER_VERSION,
            "rows_review": review_count,
            "duplicate_rows": int(validation["Duplicate Invoice/Item"].fillna(False).astype(bool).sum()),
        }
        conn.execute(
            "INSERT INTO normalization_runs(batch_id,source_type,rows_seen,rows_normalized,rows_skipped,status,details_json) VALUES(?,?,?,?,?,?,?)",
            (batch_id, batch["source_type"], rows_seen, len(cleaned), 0, "COMPLETED", json.dumps(details, ensure_ascii=False)),
        )
        conn.execute(
            "INSERT INTO audit_events(entity_type,entity_id,action,reason,after_json) VALUES(?,?,?,?,?)",
            ("sales_cleaning", str(batch_id), "CLEANED", f"Processed with {SAP_CLEANER_VERSION}; source rows preserved.", json.dumps(details)),
        )
        return {"batch_id": batch_id, "rows_seen": rows_seen, "rows_normalized": len(cleaned), "rows_review": review_count, "already_current": False, "cleaner_version": SAP_CLEANER_VERSION}


def normalize_all_sales_batches(force=False):
    with get_connection() as conn:
        ids = conn.execute(
            "SELECT batch_id FROM source_batches WHERE source_type='SAP Item-wise Sales' AND status!='VOIDED' ORDER BY batch_id"
        ).fetchall()
    return [normalize_sales_batch(r["batch_id"], force=force) for r in ids]


# Existing SAP Export Sales / EDIS normalization is retained unchanged.
def clean(value):
    if value is None:
        return ""
    return str(value).strip()


def normalize_invoice_no(value):
    return re.sub(r"\s+", "", clean(value)).upper()


def normalize_amount(value):
    value = clean(value).replace(",", "").replace("₹", "").replace("$", "")
    if not value:
        return None
    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]
    elif value.endswith("-"):
        value = "-" + value[:-1].strip()
    try:
        number = Decimal(value)
        if not number.is_finite():
            return None
        return str(number.quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def _get(payload, *keys):
    for key in keys:
        if key in payload:
            return clean(payload.get(key))
    return ""


def normalize_batch(batch_id):
    """Normalize one SAP Export Sales or EDIS batch. Safe to run repeatedly."""
    with get_connection() as conn:
        batch = conn.execute("SELECT source_type,status FROM source_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not batch:
            raise ValueError(f"Batch {batch_id} not found")
        if batch["status"] == "VOIDED":
            raise ValueError("A voided batch cannot be normalized.")
        source_type = batch["source_type"]
        if source_type not in {"SAP Export Sales", "EDIS Shipping Bills"}:
            raise ValueError("v0.2.0 normalization supports SAP Export Sales and EDIS Shipping Bills only.")
        rows = conn.execute(
            "SELECT raw_row_id, payload_json FROM raw_source_rows WHERE batch_id=? ORDER BY source_row_number", (batch_id,)
        ).fetchall()
        if source_type == "SAP Export Sales":
            existing_ids = {
                r[0] for r in conn.execute("SELECT source_raw_row_id FROM invoice_master WHERE source_batch_id=?", (batch_id,))
            }
        else:
            existing_ids = {
                r[0] for r in conn.execute("SELECT source_raw_row_id FROM shipping_bill_records WHERE source_batch_id=?", (batch_id,))
            }
        normalized = skipped = 0
        errors = []
        for row in rows:
            payload = json.loads(row["payload_json"])
            invoice_no = _get(payload, "Invoice No")
            invoice_norm = normalize_invoice_no(invoice_no)
            if not invoice_norm:
                skipped += 1
                if len(errors) < 100:
                    errors.append({"raw_row_id": row["raw_row_id"], "issue": "Missing Invoice No"})
                continue
            if row["raw_row_id"] in existing_ids:
                continue
            if source_type == "SAP Export Sales":
                conn.execute("""INSERT INTO invoice_master (
                    source_raw_row_id,source_batch_id,invoice_no,invoice_no_norm,invoice_date,party_name,
                    domestic_export,sale_type,commercial_sample,shipment_mode,courier,consignment_no,currency,
                    exchange_rate,taxable_amount,discount_amount,freight_charges,gst_amount,invoice_value,
                    city,state,branch_name,bill_to_customer,bill_to_address,ship_to_customer,ship_to_address,source_payload_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                    row["raw_row_id"], batch_id, invoice_no, invoice_norm,
                    normalize_date(_get(payload, "Invoice Date")), _get(payload, "Party Name"),
                    _get(payload, "Domestic/Export"), _get(payload, "SaleType"), _get(payload, "Commercial/Sample"),
                    _get(payload, "Mode Of Shipment"), _get(payload, "Courier"), _get(payload, "Consignment No."),
                    _get(payload, "Currency"), normalize_amount(_get(payload, "Rate")),
                    normalize_amount(_get(payload, "Taxable")), normalize_amount(_get(payload, "Total Discount")),
                    normalize_amount(_get(payload, "Freight Charges")), normalize_amount(_get(payload, "GST")),
                    normalize_amount(_get(payload, "Invoice Value")), _get(payload, "City"), _get(payload, "State"),
                    _get(payload, "Branch Name"), _get(payload, "Bill To Customer"), _get(payload, "Bill To Address"),
                    _get(payload, "Ship To Customer"), _get(payload, "Ship To Address"), row["payload_json"]
                ))
            else:
                conn.execute("""INSERT INTO shipping_bill_records (
                    source_raw_row_id,source_batch_id,invoice_no,invoice_no_norm,commercial_invoice_no,shipping_bill_no,
                    shipping_bill_date,leo_date,fob_currency_code,export_bill_value,export_type,buyer_name,buyer_country_code,
                    port_code,ad_code,invoice_amount_getting_realised,inward_amount_to_be_used,remittance_amount_utilised,
                    full_realisation_flag,ebrc_no,source_payload_json
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                    row["raw_row_id"], batch_id, invoice_no, invoice_norm,
                    _get(payload, "Commercial Invoice No"), _get(payload, "Shipping Bill No"),
                    normalize_date(_get(payload, "Shipping Bill Date")), normalize_date(_get(payload, "Leo Date")),
                    _get(payload, "Fob Currency Code"), normalize_amount(_get(payload, "Export Bill Value")),
                    _get(payload, "Export Type"), _get(payload, "Buyer Name"), _get(payload, "Buyer Country Code"),
                    _get(payload, "Port Code"), _get(payload, "AD code"),
                    normalize_amount(_get(payload, "Invoice amount getting realised")),
                    normalize_amount(_get(payload, "Inward Amount to be used")),
                    normalize_amount(_get(payload, "Remittance amount getting utilised")),
                    _get(payload, "Full Realisation Flag"), _get(payload, "Ebrc #"), row["payload_json"]
                ))
            normalized += 1
        details = {"errors": errors}
        conn.execute("INSERT INTO normalization_runs(batch_id,source_type,rows_seen,rows_normalized,rows_skipped,status,details_json) VALUES(?,?,?,?,?,?,?)",
                     (batch_id, source_type, len(rows), normalized, skipped, "COMPLETED", json.dumps(details)))
        return {"batch_id": batch_id, "source_type": source_type, "rows_seen": len(rows), "rows_normalized": normalized, "rows_skipped": skipped, "errors": errors}


def normalize_all_supported_batches():
    with get_connection() as conn:
        batches = conn.execute("SELECT batch_id FROM source_batches WHERE status!='VOIDED' AND source_type IN ('SAP Export Sales','EDIS Shipping Bills') ORDER BY batch_id").fetchall()
    return [normalize_batch(r["batch_id"]) for r in batches]
