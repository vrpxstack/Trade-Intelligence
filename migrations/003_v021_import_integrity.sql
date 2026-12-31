-- v0.2.1: batch lifecycle and import integrity metadata.
CREATE INDEX IF NOT EXISTS idx_source_batches_status_type ON source_batches(status, source_type);
CREATE TABLE IF NOT EXISTS import_integrity_events (
    integrity_event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER REFERENCES source_batches(batch_id),
    source_type TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_detail TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT OR IGNORE INTO schema_migrations(version) VALUES ('003_v021_import_integrity');
