@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Trade Intelligence - Setup and Launch

echo ============================================================
echo                 TRADE INTELLIGENCE
echo ============================================================
echo Project folder: %CD%
echo Required Python: 3.15
echo.

REM Always use the requested Python version. Do not silently fall back
REM to another Python installation.
where py >nul 2>&1
if errorlevel 1 (
    echo ERROR: The Windows Python Launcher "py" was not found.
    echo Install or repair the Python Launcher for Windows.
    goto :error
)

py -3.15 --version
if errorlevel 1 (
    echo ERROR: Python 3.15 is not installed or is not registered with py.
    goto :error
)

set "VENV_DIR=%CD%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

echo.
echo [1/3] Checking the Python 3.15 virtual environment...

if exist "%VENV_PY%" (
    "%VENV_PY%" --version 2>&1 | findstr /b /c:"Python 3.15." >nul
    if errorlevel 1 (
        echo Existing environment is broken or uses a different Python version.
        echo Recreating the local environment...
        rmdir /s /q "%VENV_DIR%"
        if exist "%VENV_DIR%" (
            echo ERROR: Could not remove the old .venv folder.
            echo Close processes using the environment and try again.
            goto :error
        )
    ) else (
        echo Existing Python 3.15 environment found.
    )
)

if not exist "%VENV_PY%" (
    echo Creating a clean Python 3.15 environment without ensurepip...
    py -3.15 -m venv --without-pip "%VENV_DIR%"
    if errorlevel 1 (
        echo ERROR: Python 3.15 could not create the virtual environment.
        goto :error
    )
)

if not exist "%VENV_PY%" (
    echo ERROR: Virtual-environment Python was not created.
    goto :error
)

"%VENV_PY%" --version
if errorlevel 1 (
    echo ERROR: The virtual-environment Python cannot be executed.
    goto :error
)

echo.
echo [2/3] Checking pip and installing project dependencies...

"%VENV_PY%" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo Pip is missing from .venv. Bootstrapping it using global Python 3.15 pip...
    py -3.15 -m pip --version
    if errorlevel 1 (
        echo ERROR: Global Python 3.15 pip is unavailable.
        goto :error
    )
    py -3.15 -m pip --python "%VENV_PY%" install --upgrade pip
    if errorlevel 1 (
        echo ERROR: Global pip could not bootstrap pip into .venv.
        echo The full pip error is shown above.
        goto :error
    )
)

"%VENV_PY%" -m pip --version
if errorlevel 1 (
    echo ERROR: Pip is still unavailable inside .venv.
    goto :error
)

set "FORCE_PIP=0"
if /i "%~1"=="--update-deps" set "FORCE_PIP=1"

set "NEED_PIP=%FORCE_PIP%"
if "%NEED_PIP%"=="0" (
    "%VENV_PY%" -m pip check >nul 2>&1
    if errorlevel 1 set "NEED_PIP=1"
    "%VENV_PY%" -m streamlit --version >nul 2>&1
    if errorlevel 1 set "NEED_PIP=1"
)

if "%NEED_PIP%"=="1" (
    "%VENV_PY%" -m pip install --disable-pip-version-check -r "%CD%\requirements.txt"
    if errorlevel 1 (
        echo ERROR: Dependency installation failed.
        echo Review the package or wheel compatibility error shown above.
        goto :error
    )
) else (
    echo Dependencies already satisfied; skipping pip install for offline launch.
    echo Run "run_windows.bat --update-deps" to refresh packages when online.
)

"%VENV_PY%" -m pip check
if errorlevel 1 (
    echo ERROR: Installed packages have dependency conflicts.
    goto :error
)

"%VENV_PY%" -m streamlit --version
if errorlevel 1 (
    echo ERROR: Streamlit cannot start. Review the error above.
    goto :error
)

echo.
echo [3/3] Starting Trade Intelligence...
echo The application will open at http://localhost:8502.
echo Keep this window open while using the application.
echo.
"%VENV_PY%" -m streamlit run "%CD%\app.py" --server.address localhost --server.port 8502 --server.headless true
if errorlevel 1 goto :error

goto :end

:error
echo.
echo SETUP OR APPLICATION STARTUP FAILED.
echo Python requirement: 3.15
echo Environment: %VENV_DIR%
echo Capture the complete error output above for troubleshooting.
echo.
pause
exit /b 1

:end
echo.
echo Trade Intelligence has stopped.
pause
endlocal
