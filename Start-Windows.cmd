@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "NoDefaultCurrentDirectoryInExePath=1"
set "MODE="
if defined LLMBENCH_ZH_GUI set "MODE=gui --lang zh"
py -3 -I -S -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    py -3 -E -S -B -X utf8 bench.py %MODE%
    goto finish
)
python -I -S -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 (
    python -E -S -B -X utf8 bench.py %MODE%
    goto finish
)
echo Python 3.10 or later is required. See README.md for setup.
pause
exit /b 1
:finish
set "RESULT=%ERRORLEVEL%"
if defined LLMBENCH_ZH_GUI if "%RESULT%"=="0" exit /b 0
echo.
pause
exit /b %RESULT%
