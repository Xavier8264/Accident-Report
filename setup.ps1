<#
  setup.ps1 -- one-time, idempotent installer for the Accident Report app.

  Safe to run repeatedly. Works on a locked-down PC with NO admin rights and NO
  internet (see -Offline). Ported from the Bay Tracker's proven setup.ps1;
  changed only what this app needs:
      env var  ACCIDENTREPORT_DATA   default data  C:\AccidentReportData
      service  AccidentReport        port          5055        wsgi  app:app
      imports  waitress, flask, requests

  Scenarios:
    powershell -ExecutionPolicy Bypass -File .\setup.ps1
        No-admin foreground install. Sets ACCIDENTREPORT_DATA (User scope),
        creates the DB, and drops the "Start Accident Report" desktop shortcut.

    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Offline
        Air-gapped install from .\wheelhouse (pip --no-index).

    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallService -OpenFirewall
        Elevated install that also registers the auto-start service and opens the
        firewall port. Needs admin + tools\nssm.exe vendored.

  The desktop shortcut is created at the END of EVERY path -- that is the
  "shortcut is added automatically when installed" requirement.
#>
[CmdletBinding()]
param(
    [switch]$Offline,
    [switch]$InstallService,
    [switch]$OpenFirewall,
    [int]$Port = 5055,
    [string]$DataDir = "",
    [string]$ServiceName = "AccidentReport",
    [switch]$OpenReport            # passed through to make_shortcut.ps1
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
Set-Location $repo

function Say  ($m) { Write-Host $m -ForegroundColor Cyan }
function Good ($m) { Write-Host $m -ForegroundColor Green }
function Warn ($m) { Write-Host $m -ForegroundColor Yellow }
function Die  ($m) { Write-Host "[X] $m" -ForegroundColor Red; exit 1 }

$isAdmin = ([Security.Principal.WindowsPrincipal]`
    [Security.Principal.WindowsIdentity]::GetCurrent()`
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

Say "== Accident Report setup =="
Say "   repo: $repo"
Say ("   elevated: {0}" -f $isAdmin)

# ---- 1. find a Python 3 interpreter -----------------------------------------
$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $py = "py -3" }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = "python" }
else { Die "Python 3 not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH')." }
Good "[OK] Python launcher: $py"

# ---- 2. create the repo-local venv ------------------------------------------
$venv = Join-Path $repo ".venv"
$venvPy = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Say "[*] Creating virtual environment (.venv)..."
    if ($py -eq "py -3") { & py -3 -m venv $venv } else { & python -m venv $venv }
    if (-not (Test-Path $venvPy)) { Die "venv creation failed (no $venvPy)." }
}
Good "[OK] venv: $venvPy"

# ---- 3. decide online vs offline --------------------------------------------
function Test-PyPI {
    # HEAD to PyPI over HTTPS. Corporate networks block ICMP ping but allow HTTPS,
    # so NEVER use ping here -- that would false-negative and force offline wrongly.
    try {
        Invoke-WebRequest -Uri "https://pypi.org/simple/" -Method Head -TimeoutSec 5 -UseBasicParsing | Out-Null
        return $true
    } catch { return $false }
}

$useOffline = $Offline
if (-not $useOffline) {
    if (-not (Test-PyPI)) {
        Warn "[!] PyPI is unreachable over HTTPS -- switching to offline install."
        $useOffline = $true
    }
}

# ---- 4. offline ABI guard ----------------------------------------------------
# Compiled wheels (MarkupSafe, charset-normalizer) are tagged cp3XX. If the
# wheelhouse was built for a different Python, fail FAST with an actionable
# message rather than installing a broken/empty set.
$wheelhouse = Join-Path $repo "wheelhouse"
if ($useOffline) {
    if (-not (Test-Path $wheelhouse)) {
        Die "Offline install requested but .\wheelhouse is missing. On a connected PC run: $py -m pip download -r requirements.txt -d wheelhouse"
    }
    $pyTag = & $venvPy -c "import sys;print(f'cp{sys.version_info.major}{sys.version_info.minor}')"
    $compiled = Get-ChildItem (Join-Path $wheelhouse "*.whl") -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match "-cp\d{2,3}-" -and $_.Name -notmatch "py3-none" }
    if ($compiled) {
        $match = $compiled | Where-Object { $_.Name -match "-$pyTag-" }
        if (-not $match) {
            $have = ($compiled | ForEach-Object { ($_.Name -split "-")[-3] } | Sort-Object -Unique) -join ", "
            Die "Wheelhouse ABI mismatch: this venv is $pyTag but the compiled wheels are for [$have]. Re-run 'pip download' on a machine with Python $pyTag, or install online."
        }
    }
    Good "[OK] wheelhouse matches $pyTag"
}

# ---- 5. install dependencies -------------------------------------------------
Say "[*] Installing dependencies..."
if ($useOffline) {
    & $venvPy -m pip install --no-index --find-links $wheelhouse -r (Join-Path $repo "requirements.txt")
} else {
    & $venvPy -m pip install --upgrade pip | Out-Null
    & $venvPy -m pip install -r (Join-Path $repo "requirements.txt")
}
if ($LASTEXITCODE -ne 0) { Die "pip install failed (exit $LASTEXITCODE)." }

# ---- 6. PROVE the install ----------------------------------------------------
& $venvPy -c "import waitress, flask, requests"
if ($LASTEXITCODE -ne 0) { Die "Import check failed (waitress/flask/requests). Install is incomplete -- not proceeding." }
Good "[OK] imports verified (waitress, flask, requests)"

# ---- 7. data folder + ACCIDENTREPORT_DATA -----------------------------------
function Resolve-DataDir {
    param([string]$Explicit)
    if ($Explicit) { return $Explicit }
    $existing = [Environment]::GetEnvironmentVariable("ACCIDENTREPORT_DATA", "Machine")
    if (-not $existing) { $existing = [Environment]::GetEnvironmentVariable("ACCIDENTREPORT_DATA", "User") }
    if ($existing) { return $existing }
    $drive = if ($env:SystemDrive) { $env:SystemDrive } else { "C:" }
    return "$drive\AccidentReportData"
}
$data = Resolve-DataDir -Explicit $DataDir
if ($data -match "OneDrive|Dropbox|Google Drive|GoogleDrive") {
    Warn "[!] Data dir looks cloud-synced: $data"
    Warn "    Cloud sync corrupts live SQLite. Consider a plain local path (set -DataDir)."
}
if (-not (Test-Path $data)) { New-Item -ItemType Directory -Force -Path $data | Out-Null }

# Machine scope if elevated, else User scope (the no-admin path).
$scope = "User"
if ($isAdmin) {
    try {
        [Environment]::SetEnvironmentVariable("ACCIDENTREPORT_DATA", $data, "Machine")
        $scope = "Machine"
    } catch {
        [Environment]::SetEnvironmentVariable("ACCIDENTREPORT_DATA", $data, "User")
        $scope = "User"
    }
} else {
    [Environment]::SetEnvironmentVariable("ACCIDENTREPORT_DATA", $data, "User")
}
$env:ACCIDENTREPORT_DATA = $data      # for this process (init_db below)
Good "[OK] ACCIDENTREPORT_DATA = $data  (scope: $scope)"

# ---- 8. initialize the database (non-destructive) ---------------------------
Say "[*] Initializing database..."
& $venvPy (Join-Path $repo "init_db.py")
if ($LASTEXITCODE -ne 0) { Die "init_db.py failed (exit $LASTEXITCODE)." }
Good "[OK] database ready"

# ---- 9. optional firewall rule (needs admin) --------------------------------
if ($OpenFirewall) {
    if (-not $isAdmin) {
        Warn "[!] -OpenFirewall needs admin. Skipping firewall rule (app still works locally)."
    } else {
        $rule = "Accident Report ($Port)"
        netsh advfirewall firewall delete rule name="$rule" | Out-Null
        netsh advfirewall firewall add rule name="$rule" dir=in action=allow protocol=TCP localport=$Port | Out-Null
        Good "[OK] firewall opened for TCP $Port"
    }
}

# ---- 10. optional auto-start service (needs admin + nssm) --------------------
if ($InstallService) {
    $nssm = Join-Path $repo "tools\nssm.exe"
    if (-not $isAdmin) {
        Warn "[!] -InstallService needs admin. Skipping service (foreground install still complete)."
    } elseif (-not (Test-Path $nssm)) {
        Warn "[!] tools\nssm.exe not found. Skipping service. See tools\README.txt to vendor it."
    } else {
        # NSSM writes progress AND errors to stderr; under Stop a redirected
        # native-stderr line becomes a terminating NativeCommandError. Relax to
        # Continue around nssm and only pre-clean an existing service.
        $eap = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        try {
            if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
                & $nssm stop $ServiceName | Out-Null
                & $nssm remove $ServiceName confirm | Out-Null
            }
            & $nssm install $ServiceName $venvPy "-m" "waitress" "--listen=0.0.0.0:$Port" "--threads=8" "app:app" | Out-Null
            & $nssm set $ServiceName AppDirectory $repo | Out-Null
            & $nssm set $ServiceName AppEnvironmentExtra "ACCIDENTREPORT_DATA=$data" | Out-Null
            & $nssm set $ServiceName Start SERVICE_AUTO_START | Out-Null
            & $nssm start $ServiceName | Out-Null
        } finally {
            $ErrorActionPreference = $eap
        }
        Good "[OK] service '$ServiceName' installed and started"
    }
}

# ---- 11. ALWAYS create the desktop shortcut ---------------------------------
Say "[*] Creating desktop shortcut..."
$mk = Join-Path $repo "make_shortcut.ps1"
$mkArgs = @{ Port = $Port }
if ($OpenReport) { $mkArgs["OpenReport"] = $true }
& $mk @mkArgs

# ---- 12. summary -------------------------------------------------------------
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress -notmatch "^127\." -and $_.PrefixOrigin -ne "WellKnown" } |
       Select-Object -First 1).IPAddress
if (-not $ip) { $ip = "localhost" }

Write-Host ""
Good "== Setup complete =="
Write-Host "   Start it:  double-click 'Start Accident Report' on the Desktop"
Write-Host "   This PC:   http://localhost:$Port/incident"
Write-Host "   Network:   http://$ip`:$Port/incident   (needs -OpenFirewall for other devices)"
Write-Host "   Data dir:  $data"
