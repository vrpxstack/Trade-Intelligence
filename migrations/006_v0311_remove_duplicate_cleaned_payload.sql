-- v0.3.11: raw_source_rows is the sole owner of original SAP Item-wise Sales JSON.
-- Cleaned facts retain source_raw_row_id for traceability, but no duplicate payload.
BEGIN IMMEDIATE;
CREATE TABLE cleaned_sales_fact_lines_v0311 (
    sales_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_raw_row_id INTEGER NOT NULL UNIQUE REFERENCES raw_source_rows(raw_row_id),
    source_batch_id INTEGER NOT NULL REFERENCES source_batches(batch_id),
    document_type TEXT, party_code TEXT, party_name TEXT, sale_classification TEXT,
    branch TEXT, invoice_no TEXT, sale_type TEXT, sale_nature TEXT, sale_category TEXT,
    invoice_date TEXT, invoice_month TEXT, product_code TEXT, product_family TEXT,
    hsn_code TEXT, serial_batch_no TEXT, quantity REAL, uom TEXT, line_amount REAL,
    cgst_amount REAL, cgst_rate REAL, sgst_amount REAL, sgst_rate REAL,
    igst_amount REAL, igst_rate REAL, total_gst_rate REAL, total_amount REAL,
    division TEXT, ar_credit_memo TEXT,
    cleaner_version TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO cleaned_sales_fact_lines_v0311 (
    sales_line_id, source_raw_row_id, source_batch_id, document_type, party_code, party_name,
    sale_classification, branch, invoice_no, sale_type, sale_nature, sale_category,
    invoice_date, invoice_month, product_code, product_family, hsn_code, serial_batch_no,
    quantity, uom, line_amount, cgst_amount, cgst_rate, sgst_amount, sgst_rate,
    igst_amount, igst_rate, total_gst_rate, total_amount, division, ar_credit_memo,
    cleaner_version, created_at
)
SELECT sales_line_id, source_raw_row_id, source_batch_id, document_type, party_code, party_name,
       sale_classification, branch, invoice_no, sale_type, sale_nature, sale_category,
       invoice_date, invoice_month, product_code, product_family, hsn_code, serial_batch_no,
       quantity, uom, line_amount, cgst_amount, cgst_rate, sgst_amount, sgst_rate,
       igst_amount, igst_rate, total_gst_rate, total_amount, division, ar_credit_memo,
       cleaner_version, created_at
FROM cleaned_sales_fact_lines;
DROP TABLE cleaned_sales_fact_lines;
ALTER TABLE cleaned_sales_fact_lines_v0311 RENAME TO cleaned_sales_fact_lines;
CREATE INDEX idx_clean_sales_date ON cleaned_sales_fact_lines(invoice_date);
CREATE INDEX idx_clean_sales_product ON cleaned_sales_fact_lines(product_code);
CREATE INDEX idx_clean_sales_family ON cleaned_sales_fact_lines(product_family);
CREATE INDEX idx_clean_sales_division ON cleaned_sales_fact_lines(division);
CREATE INDEX idx_clean_sales_branch ON cleaned_sales_fact_lines(branch);
CREATE INDEX idx_clean_sales_customer ON cleaned_sales_fact_lines(party_name);
CREATE INDEX idx_clean_sales_party_code ON cleaned_sales_fact_lines(party_code);
CREATE INDEX idx_clean_sales_invoice ON cleaned_sales_fact_lines(invoice_no);
CREATE INDEX idx_clean_sales_type ON cleaned_sales_fact_lines(sale_type, sale_nature, sale_category);
CREATE INDEX idx_clean_sales_batch ON cleaned_sales_fact_lines(source_batch_id);
CREATE INDEX idx_clean_sales_date_division ON cleaned_sales_fact_lines(invoice_date, division);
CREATE INDEX idx_clean_sales_date_product ON cleaned_sales_fact_lines(invoice_date, product_code);
CREATE INDEX idx_clean_sales_date_family ON cleaned_sales_fact_lines(invoice_date, product_family);
CREATE INDEX idx_clean_sales_product_nocase ON cleaned_sales_fact_lines(product_code COLLATE NOCASE);
CREATE INDEX idx_clean_sales_customer_nocase ON cleaned_sales_fact_lines(party_name COLLATE NOCASE);
CREATE INDEX idx_clean_sales_invoice_nocase ON cleaned_sales_fact_lines(invoice_no COLLATE NOCASE);
INSERT OR IGNORE INTO schema_migrations(version) VALUES ('006_v0311_remove_duplicate_cleaned_payload');
COMMIT;
