-- v0.2.0 additive migration. Existing raw and legacy tables are untouched.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS invoice_master (
    invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    invoice_no TEXT NOT NULL,
    invoice_no_norm TEXT NOT NULL,
    invoice_date TEXT,
    party_name TEXT,
    domestic_export TEXT,
    sale_type TEXT,
    commercial_sample TEXT,
    shipment_mode TEXT,
    courier TEXT,
    consignment_no TEXT,
    currency TEXT,
    exchange_rate TEXT,
    taxable_amount TEXT,
    discount_amount TEXT,
    freight_charges TEXT,
    gst_amount TEXT,
    invoice_value TEXT,
    city TEXT,
    state TEXT,
    branch_name TEXT,
    bill_to_customer TEXT,
    bill_to_address TEXT,
    ship_to_customer TEXT,
    ship_to_address TEXT,
    source_payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_invoice_master_no ON invoice_master(invoice_no_norm);
CREATE INDEX IF NOT EXISTS idx_invoice_master_date ON invoice_master(invoice_date);
CREATE INDEX IF NOT EXISTS idx_invoice_master_party ON invoice_master(party_name);

CREATE TABLE IF NOT EXISTS shipping_bill_records (
    shipping_bill_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    invoice_no TEXT,
    invoice_no_norm TEXT,
    commercial_invoice_no TEXT,
    shipping_bill_no TEXT,
    shipping_bill_date TEXT,
    leo_date TEXT,
    fob_currency_code TEXT,
    export_bill_value TEXT,
    export_type TEXT,
    buyer_name TEXT,
    buyer_country_code TEXT,
    port_code TEXT,
    ad_code TEXT,
    invoice_amount_getting_realised TEXT,
    inward_amount_to_be_used TEXT,
    remittance_amount_utilised TEXT,
    full_realisation_flag TEXT,
    ebrc_no TEXT,
    source_payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_shipping_invoice ON shipping_bill_records(invoice_no_norm);
CREATE INDEX IF NOT EXISTS idx_shipping_bill_no ON shipping_bill_records(shipping_bill_no);

CREATE TABLE IF NOT EXISTS invoice_shipping_reconciliation (
    reconciliation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES invoice_master(invoice_id),
    shipping_bill_id INTEGER REFERENCES shipping_bill_records(shipping_bill_id),
    status TEXT NOT NULL,
    match_method TEXT,
    value_difference TEXT,
    currency_match INTEGER,
    reviewed INTEGER NOT NULL DEFAULT 0,
    review_note TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(invoice_id, shipping_bill_id)
);
CREATE INDEX IF NOT EXISTS idx_isr_status ON invoice_shipping_reconciliation(status);
CREATE INDEX IF NOT EXISTS idx_isr_invoice ON invoice_shipping_reconciliation(invoice_id);

CREATE TABLE IF NOT EXISTS normalization_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    source_type TEXT NOT NULL,
    rows_seen INTEGER NOT NULL DEFAULT 0,
    rows_normalized INTEGER NOT NULL DEFAULT 0,
    rows_skipped INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    details_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO schema_migrations(version) VALUES ('002_v020_normalized_reconciliation');
