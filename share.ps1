# share.ps1 - start Wnesny on http://localhost:5000 so a Cloudflare quick tunnel can give a TEMPORARY link.
# This is not hosting: the link works only while this window (and the tunnel window) stay open.
# Run from the project root:  powershell -ExecutionPolicy Bypass -File .\share.ps1
# It never starts the tunnel itself, never signs in to anything and adds no library.

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

# 1. Never with the Production config (checked again inside Python after .env is loaded).
if ($env:FLASK_CONFIG -eq "production") {
    Write-Host "Refusing to run: FLASK_CONFIG is 'production'. share.ps1 is for temporary demo links only." -ForegroundColor Red
    exit 1
}

# 2. The project's virtual environment.
$activate = Join-Path $PSScriptRoot "venv\Scripts\Activate.ps1"
if (-not (Test-Path $activate)) {
    Write-Host "No virtual environment at venv\. Create it first (see the project README)." -ForegroundColor Red
    exit 1
}
. $activate

# 3. Port 5000 must be free (stop any other dev server first).
if (Get-NetTCPConnection -LocalPort 5000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Port 5000 is already in use. Stop the other server (for example 'python run.py') and try again." -ForegroundColor Red
    exit 1
}

# 4. A real secret key. Without one the app falls back to a well-known development key, and anyone on the
#    public link could forge a session cookie. If .env does not set SECRET_KEY, use a random key for THIS run
#    only (nothing is written to disk; everyone is signed out when the script stops).
$envFile = Join-Path $PSScriptRoot ".env"
$keyInEnvFile = (Test-Path $envFile) -and (Select-String -Path $envFile -Pattern '^\s*SECRET_KEY\s*=\s*\S' -Quiet)
if (-not $env:SECRET_KEY -and -not $keyInEnvFile) {
    $bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:SECRET_KEY = [Convert]::ToBase64String($bytes)
    Write-Host "No SECRET_KEY in .env: using a random key for this run only (sign-ins end when you stop the script)." -ForegroundColor Yellow
}

# 5. Reminders.
Write-Host ""
Write-Host "Before sharing:" -ForegroundColor Cyan
Write-Host "  - Refresh the demo first (instant drivers go stale after INSTANT_LOCATION_FRESH_S seconds):"
Write-Host "      venv\Scripts\flask --app run refresh-demo"
Write-Host "  - Then, in a SECOND PowerShell window, start the tunnel (needs a recent cloudflared, 2026.9.3 or later):"
Write-Host "      cloudflared tunnel --url http://localhost:5000 --allowed-mail <friend email>" -ForegroundColor Green
Write-Host "    Share the https://...trycloudflare.com link that cloudflared prints."
Write-Host ""
Write-Host "Warnings:" -ForegroundColor Yellow
Write-Host "  - Without --allowed-mail, ANYONE who has the link can reach the app."
Write-Host "  - Demo accounts (@demo.wnesny.test) share a PUBLIC password. Do not put real personal data in this copy."
Write-Host "  - Everyone arriving through the tunnel shares one address for the failed-login limit."
Write-Host "  - Stop with Ctrl+C here, and close the tunnel window, when you are done. The link stops working."
Write-Host ""

# 6. Start the existing app factory (via run.py, which loads .env) with the debugger AND the reloader OFF.
python -c @"
import sys
from run import app
if app.config.get('CONFIG_NAME') == 'production':
    sys.exit('Refusing to run: the Production config is active (check FLASK_CONFIG in .env).')
if app.config.get('SECRET_KEY') in (None, '', 'dev-only-change-me'):
    sys.exit('Refusing to run: SECRET_KEY is the public development value. Set a real one in .env.')
print('Wnesny is running on http://localhost:5000 (debugger off, reloader off). Press Ctrl+C to stop.')
app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)
"@
exit $LASTEXITCODE
