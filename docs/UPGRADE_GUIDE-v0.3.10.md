# Upgrade Guide – Trade Intelligence v0.3.10

## Important: launcher baseline
v0.3.10 is based on v0.3.8 and retains the v0.3.8 Windows launcher, including its Python 3.15 virtual-environment creation and pip bootstrap. It does not use the v0.3.9 no-virtual-environment approach.

## Upgrade steps
1. Close Trade Intelligence and its launcher window.
2. Back up the existing private SQLite database folder.
3. Extract v0.3.10 into a new application folder. Do not overwrite the only copy of the previous release.
4. Keep the existing private database folder and saved database location unchanged.
5. Keep `sap_sales_cleaner_profile.json` in the private database folder; do not move it into the application folder.
6. Run `run_windows.bat`. The launcher requires Python 3.15 and uses the project `.venv`.
7. Confirm the existing sales data and import history are visible before continuing operational work.

## Changes
- Sales Explorer KPI text wraps responsively to reduce clipping.
- Transit Insurance defaults to Total Amount (Incl. GST) and Invoice + 10%.
- Sales Explorer adds quantity metrics grouped by UOM.
- Sales Explorer adds MoM and YoY comparisons for sales and UOM-aware quantities.
- Top Product Families offers Top 5 and Top 10.
- Charts use Indian number grouping on numeric axes, labels and hover values.

## Data safety
No database migration is introduced. The release does not intentionally alter existing SQLite records, imported source rows, batch history or the private cleaner profile. Test against a database backup first.

## Verification
Run `python -m unittest discover -s tests -v` from the project root. The Windows launcher must also be tested on the target Windows PC; static review in the build environment is not a substitute for that test.
