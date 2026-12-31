# Test report – v0.3.7

## Source changes
- Reviewed the v0.3.6 Windows launcher and requirements.
- Updated `run_windows.bat` to select Python 3.15 explicitly.
- Added venv validation, pip bootstrap via global pip's `--python` option, dependency import verification, and stage-specific diagnostics.
- Preserved the application requirements and database separation model.

## Verification
- Static inspection confirms the launcher no longer calls `ensurepip`.
- Static inspection confirms Python 3.15 is selected explicitly and no fallback interpreter is used.
- The application test suite is run during packaging.

## Environment limitation
The target user's Windows Python 3.15 installation is not available in this build environment. Therefore, the new Windows launcher flow and pip `--python` bootstrap have not been executed on that PC. The first run should confirm whether pip can bootstrap into this specific environment. Dependency wheel availability under Python 3.15 is also determined at installation time.
