@echo off
rem Double-click to run Wnesny locally: opens a terminal, updates the local database, starts the site on
rem http://127.0.0.1:5050 and opens it in the browser. Close this window (or press Ctrl+C) to stop the site.
setlocal
title Wnesny - local server
cd /d "%~dp0"

set "PORT=5050"
set "URL=http://127.0.0.1:%PORT%"
set "PY=venv\Scripts\python.exe"

echo.
echo  ===============================================
echo    Wnesny - starting the local site
echo  ===============================================
echo.

if not exist "%PY%" (
    echo  [!] No Python environment at venv\. Create it first ^(see README.md^).
    goto :end
)

rem Already running? Then just open it.
netstat -ano | findstr /r /c:":%PORT% .*LISTENING" >nul
if not errorlevel 1 (
    echo  The site is already running on %URL%
    if not defined WANESNY_NO_BROWSER start "" "%URL%"
    goto :end
)

echo  [1/2] Updating the local database ^(keeps all data^)...
"%PY%" -m flask --app run db upgrade
if errorlevel 1 (
    echo.
    echo  [!] The database update failed. Read the message above.
    goto :end
)

echo.
echo  [2/2] Starting the site on %URL%
echo        Keep this window open while you use the site. Close it or press Ctrl+C to stop.
echo.
if not defined WANESNY_NO_BROWSER start "" cmd /c "timeout /t 3 /nobreak >nul & start "" %URL%"
"%PY%" -m flask --app run run --port %PORT% --no-reload

:end
echo.
pause
endlocal
