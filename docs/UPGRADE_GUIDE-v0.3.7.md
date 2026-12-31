# Upgrade to Trade Intelligence v0.3.7

1. Close Trade Intelligence.
2. Extract v0.3.7 into a new application folder (or replace the application code after making a backup).
3. Keep your existing private SQLite database folder and its AppData location unchanged.
4. Keep `sap_sales_cleaner_profile.json` in the private database folder; do not put it in the public application folder.
5. Run `run_windows.bat`.

## Python requirement

This release explicitly requires Python 3.15 and the Windows `py` launcher. It creates `.venv` without `ensurepip`, then uses the global Python 3.15 pip with pip's `--python` option to bootstrap pip into the virtual environment. This is intended to avoid the `ensurepip` subprocess failure reported on the target PC.

If an old `.venv` is from another Python version or cannot run, the launcher recreates it. The launcher does not delete or modify the SQLite database folder.

If dependency installation fails after pip is available, capture the complete package error; this may indicate that a dependency does not yet provide a compatible Python 3.15 wheel.

No SQLite schema migration is included in this release.
