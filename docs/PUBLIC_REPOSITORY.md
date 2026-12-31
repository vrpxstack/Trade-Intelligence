# Public repository layout and data protection

The Git repository contains application code. The SQLite database and imported records remain in a separately selected private folder.

## Files outside Git

- SQLite database files and WAL/SHM sidecars.
- Imported source documents and exports.
- Customer, invoice, remittance and other operational records.
- Local settings, credentials, tokens and logs.

## Before pushing

```powershell
git status --short
git check-ignore -v database\export_intelligence.db
```

Confirm no source documents, database files, credentials, logs or company-specific operational records are staged. Use synthetic examples only.
