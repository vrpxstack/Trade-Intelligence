-- v0.3.12: allow UNMATCHED_SHIPPING_BILL (invoice_id NULL), prevent duplicate
-- NULL-sided reconciliation rows, and store record_fingerprint for incremental diffing.
BEGIN IMMEDIATE;
CREATE TABLE invoice_shipping_reconciliation_v0312 (
    reconciliation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER REFERENCES invoice_master(invoice_id),
    shipping_bill_id INTEGER REFERENCES shipping_bill_records(shipping_bill_id),
    status TEXT NOT NULL,
    match_method TEXT,
    value_difference TEXT,
    currency_match INTEGER,
    reviewed INTEGER NOT NULL DEFAULT 0,
    review_note TEXT,
    record_fingerprint TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (invoice_id IS NOT NULL OR shipping_bill_id IS NOT NULL),
    UNIQUE (invoice_id, shipping_bill_id)
);

INSERT INTO invoice_shipping_reconciliation_v0312 (
    reconciliation_id, invoice_id, shipping_bill_id, status, match_method,
    value_difference, currency_match, reviewed, review_note, updated_at
)
SELECT reconciliation_id, invoice_id, shipping_bill_id, status, match_method,
       value_difference, currency_match, reviewed, review_note, updated_at
FROM invoice_shipping_reconciliation;

DROP TABLE invoice_shipping_reconciliation;
ALTER TABLE invoice_shipping_reconciliation_v0312 RENAME TO invoice_shipping_reconciliation;

CREATE INDEX idx_isr_status ON invoice_shipping_reconciliation(status);
CREATE INDEX idx_isr_invoice ON invoice_shipping_reconciliation(invoice_id);
CREATE INDEX idx_isr_shipping_bill ON invoice_shipping_reconciliation(shipping_bill_id);
CREATE UNIQUE INDEX idx_isr_unique_unmatched_inv
    ON invoice_shipping_reconciliation(invoice_id)
    WHERE shipping_bill_id IS NULL;
CREATE UNIQUE INDEX idx_isr_unique_unmatched_sb
    ON invoice_shipping_reconciliation(shipping_bill_id)
    WHERE invoice_id IS NULL;
INSERT OR IGNORE INTO schema_migrations(version) VALUES ('007_v0312_reconciliation_and_indexes');
COMMIT;
