@echo off
setlocal
title YourWorld - Local Rules Rehearsal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\Start-YourWorld.ps1" -Mode stub %*
set "YOURWORLD_EXIT=%ERRORLEVEL%"
echo.
pause
exit /b %YOURWORLD_EXIT%
