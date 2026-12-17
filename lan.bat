@echo off
rem Double-click to open Wnesny on your phone: starts the site for devices on the SAME Wi-Fi and prints the link
rem (for example http://192.168.1.20:5050). Use your own Wi-Fi or hotspot, not a public network. Close the window to stop.
setlocal
title Wnesny - phone link
cd /d "%~dp0"

set "PY=venv\Scripts\python.exe"
call setup_venv.bat
if errorlevel 1 goto :end

echo.
echo  [1/2] Updating the local database ^(keeps all data^)...
"%PY%" -m flask --app run db upgrade
if errorlevel 1 (
    echo  [!] The database update failed. Read the message above.
    goto :end
)

echo.
echo  [2/2] Starting the site for your network...
"%PY%" run_lan.py

:end
echo.
pause
endlocal
