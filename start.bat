@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage_services.ps1" start
if errorlevel 1 (
    echo.
    echo Startup failed. Check the message above and logs in %%TEMP%%\decision-compass.
    pause
)
