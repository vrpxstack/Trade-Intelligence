"""CLI baseline capture for Trade Intelligence database size, payload bytes, and query plans.

Usage (from project root):
    python -m scripts.db_baseline --db "D:\\path\\to\\copy_of_export_intelligence.db"
    python -m scripts.db_baseline --record   # append snapshot to private DB folder history
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import config
from core.db_maintenance_service import (
    get_database_diagnostics,
    measure_query_plans,
    record_diagnostics_snapshot,
    run_integrity_and_fk_check,
)


def main():
    parser = argparse.ArgumentParser(description="Capture a read-only SQLite baseline snapshot.")
    parser.add_argument("--db", help="Path to SQLite database file (defaults to configured DATABASE_PATH).")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text summary.")
    parser.add_argument("--record", action="store_true", help="Append snapshot to db_baseline_history.jsonl in the DB folder.")
    parser.add_argument("--skip-integrity", action="store_true", help="Skip PRAGMA integrity_check (faster on huge DBs).")
    args = parser.parse_args()

    if args.db:
        db_path = Path(args.db).expanduser().resolve()
        if not db_path.is_file():
            raise SystemExit(f"Database file not found: {db_path}")
        config.DATABASE_DIR = db_path.parent
        config.DATABASE_PATH = db_path

    diag = get_database_diagnostics()
    plans = measure_query_plans()
    integrity = None if args.skip_integrity else run_integrity_and_fk_check()
    if args.record:
        record_diagnostics_snapshot(diag)

    report = {"diagnostics": diag, "query_plans": plans, "integrity": integrity}
    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(f"Database: {diag['database_path']}")
    print(f"  Main DB:      {diag['db_bytes'] / (1024 * 1024):.2f} MB")
    print(f"  WAL / SHM:    {diag['wal_bytes'] / (1024 * 1024):.2f} MB / {diag['shm_bytes'] / 1024:.1f} KB")
    print(f"  Reclaimable:  {diag['reclaimable_bytes'] / (1024 * 1024):.2f} MB ({diag['freelist_count']} free pages)")
    print(f"  Journal mode: {diag['journal_mode']} | Indexes: {diag['index_count']}")
    print("\nTables:")
    for t in diag["tables"]:
        mb_payload = t["payload_bytes"] / (1024 * 1024)
        extra = f" | payload={mb_payload:.2f} MB ({t['payload_column']})" if t["payload_column"] else ""
        if t["dbstat_bytes"] is not None:
            extra += f" | dbstat={t['dbstat_bytes'] / (1024 * 1024):.2f} MB"
        print(f"  {t['table']:<32} rows={t['rows']:>9,}{extra}  [{t['role']}]")
    print("\nQuery plans:")
    for p in plans:
        if p["error"]:
            print(f"  {p['query']}: ERROR {p['error']}")
        else:
            print(f"  {p['query']}: {p['elapsed_ms']} ms")
            for step in p["plan"]:
                print(f"    - {step}")
    if integrity is not None:
        print(f"\nIntegrity OK: {integrity['ok']} (FK errors: {len(integrity['foreign_key_errors'])})")


if __name__ == "__main__":
    main()
