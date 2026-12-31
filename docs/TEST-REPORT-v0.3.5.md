# v0.3.5 Test Report

- Full unittest suite: **35 tests passed**.
- Added regression test verifies all three Transit Insurance queries exclude `Marketing` and `Bank Charges` through the existing `sale_category` field.
- Existing regression confirms Sample sales are not filtered by Sale Nature.
- Existing SAP 51-column import, duplicate rollback, cleaner classification, database and analytics tests passed.
- No database migration introduced.

Tests were run in the provided Linux execution environment. Windows launcher behavior and the user's live database were not tested as part of this patch.
