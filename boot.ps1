<#
  boot.ps1 -- the "Start Accident Report" desktop button.

  This is what the desktop shortcut runs. It:
    1. If the AccidentReport Windows service is installed, starts it (no admin
       needed to start an already-installed service).
    2. Otherwise launches the app in the foreground via start.ps1 (a minimized
       window you can close to stop it).
    3. Waits for /healthz to answer, then opens the report form IN A NORMAL
       BROWSER WINDOW.

  DELIBERATE: we open the operator's DEFAULT browser as an ordinary window/tab
  (Start-Process on the URL). No --kiosk, no --start-fullscreen, no Chrome/Edge
  --app mode. The incident form is small and does not need the whole screen, so
  a normal resizable window is exactly what the operator gets.

  Mirrors the Bay Tracker's boot.ps1, adapted: service "AccidentReport", port 5055.
#>
[CmdletBinding()]
param(
    [int]$Port = 5055,
    [string]$ServiceName = "AccidentReport",
    [switch]$NoBrowser        # start the server but do not pop the browser
)

$repo = $PSScriptRoot
# Health check hits 127.0.0.1 (NOT "localhost"): waitress listens on IPv4
# (0.0.0.0), but "localhost" resolves to IPv6 ::1 first, which is refused and
# only falls back to IPv4 after ~2s -- longer than our 2s poll timeout, so a
# localhost probe would never succeed. 127.0.0.1 connects instantly.
$health = "http://127.0.0.1:$Port/healthz"
$form = "http://localhost:$Port/incident"   # browser handles the IPv6 fallback fine

function Test-Health {
    try {
        $r = Invoke-WebRequest -Uri $health -TimeoutSec 2 -UseBasicParsing
        return ($r.StatusCode -eq 200)
    } catch { return $false }
}

function Wait-Health {
    param([int]$TimeoutSec = 30)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-Health) { return $true }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

if (Test-Health) {
    Write-Host "[OK] Accident Report is already running." -ForegroundColor Green
} else {
    $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if ($svc) {
        Write-Host "[*] Starting the $ServiceName service..." -ForegroundColor Cyan
        $nssm = Join-Path $repo "tools\nssm.exe"
        if (Test-Path $nssm) { & $nssm start $ServiceName | Out-Null }
        else { Start-Service -Name $ServiceName -ErrorAction SilentlyContinue }
    } else {
        Write-Host "[*] No service installed -- starting in the foreground..." -ForegroundColor Cyan
        $startPs1 = Join-Path $repo "start.ps1"
        # Build ONE argument string with the script path quoted -- the repo path may
        # contain spaces (e.g. "Accident Report"), and Start-Process -ArgumentList
        # does NOT quote array elements, so an unquoted path would truncate at the space.
        $bootArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$startPs1`" -Port $Port"
        Start-Process -FilePath "powershell.exe" -ArgumentList $bootArgs `
            -WorkingDirectory $repo -WindowStyle Minimized | Out-Null
    }

    if (-not (Wait-Health -TimeoutSec 30)) {
        Write-Host "[X] Accident Report did not come up on port $Port within 30s." -ForegroundColor Red
        Write-Host "    Check the minimized PowerShell window (or the service log) for errors."
        exit 1
    }
    Write-Host "[OK] Accident Report is up." -ForegroundColor Green
}

if (-not $NoBrowser) {
    # Normal browser window -- default browser, ordinary size, NOT full screen.
    Start-Process $form
    Write-Host "     Opened $form in your browser."
}
