# Upgrade to Trade Intelligence v0.3.8

1. Close the failed v0.3.7 launcher window.
2. Extract v0.3.8 into a new application folder.
3. Keep the existing private database folder unchanged.
4. You may keep the v0.3.7 `.venv` if it contains the successfully installed dependencies; copy it only if you keep the same application folder path. Otherwise, let v0.3.8 create its own environment.
5. Run `run_windows.bat`.

This release removes inline `python -c` verification commands. It checks the Python version using `--version`, checks dependency consistency using `python -m pip check`, and checks Streamlit using `python -m streamlit --version`.

Python 3.15 remains mandatory. No database migration is included. Keep the private cleaner profile in the private database folder.
