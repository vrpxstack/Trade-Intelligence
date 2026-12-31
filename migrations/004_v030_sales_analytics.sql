-- v0.3.0: additive sales analytics fact table and editable sector mappings.
CREATE TABLE IF NOT EXISTS sales_fact_lines (
    sales_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    document_type TEXT,
    party_code TEXT,
    party_name TEXT,
    party_type TEXT,
    branch TEXT,
    invoice_no TEXT,
    invoice_date TEXT,
    invoice_month TEXT,
    product_code TEXT,
    product_family TEXT,
    hsn_code TEXT,
    sales_category TEXT,
    sales_purpose TEXT,
    sale_type TEXT,
    serial_batch_no TEXT,
    quantity REAL,
    uom TEXT,
    rate REAL,
    discount REAL,
    additional_discount REAL,
    line_amount REAL,
    cgst_amount REAL,
    sgst_amount REAL,
    igst_amount REAL,
    total_amount REAL,
    division TEXT,
    sales_employee_code TEXT,
    sales_employee_name TEXT,
    source_payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_sales_fact_date ON sales_fact_lines(invoice_date);
CREATE INDEX IF NOT EXISTS idx_sales_fact_product ON sales_fact_lines(product_code);
CREATE INDEX IF NOT EXISTS idx_sales_fact_family ON sales_fact_lines(product_family);
CREATE INDEX IF NOT EXISTS idx_sales_fact_division ON sales_fact_lines(division);
CREATE INDEX IF NOT EXISTS idx_sales_fact_customer ON sales_fact_lines(party_name);
CREATE INDEX IF NOT EXISTS idx_sales_fact_invoice ON sales_fact_lines(invoice_no);
CREATE INDEX IF NOT EXISTS idx_sales_fact_batch ON sales_fact_lines(source_batch_id);

CREATE TABLE IF NOT EXISTS sales_sector_mappings (
    mapping_id INTEGER PRIMARY KEY AUTOINCREMENT,
    mapping_type TEXT NOT NULL CHECK(mapping_type IN ('CUSTOMER','PRODUCT')),
    mapping_key TEXT NOT NULL,
    mapping_label TEXT,
    sector_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(mapping_type, mapping_key)
);
CREATE INDEX IF NOT EXISTS idx_sector_mapping_sector ON sales_sector_mappings(sector_name);

INSERT OR IGNORE INTO schema_migrations(version) VALUES ('004_v030_sales_analytics');
