@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\manage_services.ps1" stop
if errorlevel 1 (
    echo.
    echo Shutdown encountered an error.
    pause
)
