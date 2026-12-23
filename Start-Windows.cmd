@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "NoDefaultCurrentDirectoryInExePath=1"
py -3 -I -S -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -E -S -B bench.py
    goto finish
)
python -I -S -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    python -E -S -B bench.py
    goto finish
)
echo Python 3.10 or later is required. See README.md for setup.
:finish
echo.
pause
