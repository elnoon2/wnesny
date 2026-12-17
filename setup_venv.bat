@echo off
rem Makes sure venv\ works on THIS computer. A venv copied from another machine points at a Python that is not here
rem (for example "did not find executable at ...Python314..."). In that case the old folder is renamed to
rem venv.broken-moved (kept, ignored by Git) and a new venv is created and filled from requirements.txt.
rem Called by start.bat and lan.bat. Exit code 0 = venv ready.
setlocal
cd /d "%~dp0"
set "PY=venv\Scripts\python.exe"

if exist "%PY%" (
    "%PY%" -c "import flask, flask_sqlalchemy, flask_migrate, flask_login, dotenv" >nul 2>&1
    if not errorlevel 1 goto :ready
)

echo  Setting up the Python environment for this computer ^(first time only, about a minute^)...
if exist "venv" (
    if exist "venv.broken-moved" rmdir /s /q "venv.broken-moved" 2>nul
    ren "venv" "venv.broken-moved"
)

set "BASEPY="
py -3.12 --version >nul 2>&1 && set "BASEPY=py -3.12"
if not defined BASEPY ( py -3 --version >nul 2>&1 && set "BASEPY=py -3" )
if not defined BASEPY ( python --version >nul 2>&1 && set "BASEPY=python" )
if not defined BASEPY (
    echo  [!] Python is not installed ^(or not on PATH^). Install Python 3.12 from python.org and run this again.
    endlocal & exit /b 1
)

%BASEPY% -m venv venv
if errorlevel 1 (
    echo  [!] Could not create the environment.
    endlocal & exit /b 1
)
"%PY%" -m pip install --upgrade pip >nul 2>&1
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo  [!] Installing the requirements failed. Check the internet connection and run this again.
    endlocal & exit /b 1
)

:ready
endlocal & exit /b 0
