-- v0.3.1: separate cleaner-backed analytics layer. v0.3.0 fact rows remain intact.
CREATE TABLE IF NOT EXISTS cleaned_sales_fact_lines (
    sales_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    document_type TEXT, party_code TEXT, party_name TEXT, sale_classification TEXT,
    branch TEXT, invoice_no TEXT, sale_type TEXT, sale_nature TEXT, sale_category TEXT,
    invoice_date TEXT, invoice_month TEXT, product_code TEXT, product_family TEXT,
    hsn_code TEXT, serial_batch_no TEXT, quantity REAL, uom TEXT, line_amount REAL,
    cgst_amount REAL, cgst_rate REAL, sgst_amount REAL, sgst_rate REAL,
    igst_amount REAL, igst_rate REAL, total_gst_rate REAL, total_amount REAL,
    division TEXT, ar_credit_memo TEXT, source_payload_json TEXT NOT NULL,
    cleaner_version TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_clean_sales_date ON cleaned_sales_fact_lines(invoice_date);
CREATE INDEX IF NOT EXISTS idx_clean_sales_product ON cleaned_sales_fact_lines(product_code);
CREATE INDEX IF NOT EXISTS idx_clean_sales_family ON cleaned_sales_fact_lines(product_family);
CREATE INDEX IF NOT EXISTS idx_clean_sales_division ON cleaned_sales_fact_lines(division);
CREATE INDEX IF NOT EXISTS idx_clean_sales_branch ON cleaned_sales_fact_lines(branch);
CREATE INDEX IF NOT EXISTS idx_clean_sales_customer ON cleaned_sales_fact_lines(party_name);
CREATE INDEX IF NOT EXISTS idx_clean_sales_party_code ON cleaned_sales_fact_lines(party_code);
CREATE INDEX IF NOT EXISTS idx_clean_sales_invoice ON cleaned_sales_fact_lines(invoice_no);
CREATE INDEX IF NOT EXISTS idx_clean_sales_type ON cleaned_sales_fact_lines(sale_type, sale_nature, sale_category);
CREATE INDEX IF NOT EXISTS idx_clean_sales_batch ON cleaned_sales_fact_lines(source_batch_id);

CREATE TABLE IF NOT EXISTS cleaned_sales_validation (
    validation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    source_excel_row INTEGER,
    invoice_no TEXT, invoice_date TEXT, party_code TEXT, product_code TEXT,
    serial_batch_no TEXT, cgst_validation TEXT, sgst_validation TEXT, igst_validation TEXT,
    validation_status TEXT, validation_details TEXT, duplicate_invoice_item INTEGER NOT NULL DEFAULT 0,
    reconciliation_difference REAL, original_cgst_rate REAL, original_sgst_rate REAL,
    original_igst_rate REAL, cleaner_version TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_clean_validation_batch ON cleaned_sales_validation(source_batch_id);
CREATE INDEX IF NOT EXISTS idx_clean_validation_status ON cleaned_sales_validation(validation_status);
INSERT OR IGNORE INTO schema_migrations(version) VALUES ('005_v031_cleaned_sales_analytics');
CREATE INDEX IF NOT EXISTS idx_clean_sales_date_division ON cleaned_sales_fact_lines(invoice_date, division);
CREATE INDEX IF NOT EXISTS idx_clean_sales_date_product ON cleaned_sales_fact_lines(invoice_date, product_code);
CREATE INDEX IF NOT EXISTS idx_clean_sales_date_family ON cleaned_sales_fact_lines(invoice_date, product_family);

CREATE INDEX IF NOT EXISTS idx_clean_sales_product_nocase ON cleaned_sales_fact_lines(product_code COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_clean_sales_customer_nocase ON cleaned_sales_fact_lines(party_name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_clean_sales_invoice_nocase ON cleaned_sales_fact_lines(invoice_no COLLATE NOCASE);
