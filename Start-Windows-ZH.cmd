@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
set "LLMBENCH_ZH_GUI=1"
call Start-Windows.cmd
exit /b %ERRORLEVEL%
