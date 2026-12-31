# Test Report – Trade Intelligence v0.3.11

## Scope

- Remove duplicate SAP source JSON from cleaned sales facts.
- Preserve raw source payloads and cleaned-to-raw relationships.
- Preserve existing sales analytics and cleaner behaviour.
- Validate migration and compaction logic.

## Automated checks

- Python compileall: PASS.
- Existing and new unit suite: 40 tests passed.
- Windows launcher: not executed in this Linux build environment.
- Live user database migration: not executed; it must run on the user's Windows PC after backup and disk-space preflight.

## Important limitation

The current automated test suite validates the existing import and cleaner workflows. A synthetic legacy-schema migration integration test passed: one raw row and one cleaned fact were preserved, the duplicate payload column was removed, a pre-migration backup was created, and SQLite integrity returned `ok`. The production-size migration must still be validated on the user's Windows PC. Keep the generated pre-migration backup until all application checks pass.
