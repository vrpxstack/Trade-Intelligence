# Test report – v0.3.8

## Evidence from target PC
The user's v0.3.7 log confirms:
- Python 3.15.2 environment creation succeeded.
- pip 26.3.1 was installed into `.venv` using global pip's `--python` option.
- All requirements were downloaded and installed successfully.
- The final inline `python -c` import verification returned `Access is denied`.

## v0.3.8 change
- Removed inline `python -c` validation commands from the Windows launcher.
- Uses `python --version` output to check the interpreter version.
- Uses `python -m pip check` for dependency consistency.
- Uses `python -m streamlit --version` for Streamlit startup validation.
- Retains Python 3.15 selection and pip bootstrap.

## Automated verification
The existing application unittest suite is run during packaging. Windows launcher execution must still be confirmed on the user's PC.
