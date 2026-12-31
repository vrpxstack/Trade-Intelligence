# Trade Intelligence v0.3.6 Upgrade Guide

## Change
The application now displays numeric data using the Indian numbering system. Examples: `1,23,456.00`, `1,23,45,678.00`. Monetary KPI cards additionally show lakh/crore equivalents (e.g. `1.23 Cr`) alongside the exact grouped value.

## Scope and data safety
- Applies to numeric values shown in data tables, KPI cards and import/cleaner progress messages.
- Monetary table values remain in their original source units and are displayed with two decimal places.
- SQLite storage, calculations, insurance uplift, and CSV downloads are unchanged. No database migration is required.

## Installation
1. Close the running application.
2. Back up the application folder and private database folder.
3. Extract v0.3.6 into a new application folder.
4. Keep the existing private database folder and AppData database-location setting.
5. Launch `run_windows.bat`.
