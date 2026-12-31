# Test Report – Trade Intelligence v0.3.10

## Automated tests
Command: `python -m unittest discover -s tests -v`

Result: **39 tests passed**.

Coverage includes the existing import, normalization, cleaner, transit-insurance and Indian-formatting tests, plus v0.3.10 tests for:
- UOM-grouped quantity query.
- MoM / YoY comparison period selection.
- Indian-formatted Plotly chart axes and hover values.

## Source validation
- Python compilation completed successfully.
- v0.3.8 `run_windows.bat` retained as the launcher baseline.
- No database migration added.
- Transit Insurance default basis set to Total Amount (Incl. GST); uplift toggle remains enabled by default.

## Not verified here
The Windows batch launcher was not executed in this Linux build environment. Confirm first launch on the target Windows PC and verify that the existing private database folder is selected. The automated tests use synthetic data and do not validate the user's live database.
