<#
  start.ps1 -- foreground launch of the Accident Report app, by hand.

  Runs THIS repo's app with THIS repo's venv under waitress. Resolves the data
  folder (param > ACCIDENTREPORT_DATA in Process/User/Machine > default), refuses
  a cloud-synced folder (OneDrive/Dropbox/Google Drive corrupt live SQLite), and
  makes sure the port is free before binding. Ctrl+C to stop.

  Mirrors the Bay Tracker's start.ps1, adapted for this app:
    env var  ACCIDENTREPORT_DATA   default  C:\AccidentReportData
    port     5055                  wsgi     app:app
#>
[CmdletBinding()]
param(
    [string]$DataDir = "",
    [int]$Port = 5055,
    [int]$Threads = 8,
    [switch]$Force            # take over the port if something else holds it
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$venvPy = Join-Path $repo ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPy)) {
    Write-Host "[X] No venv found. Run setup first:" -ForegroundColor Red
    Write-Host "    powershell -ExecutionPolicy Bypass -File .\setup.ps1"
    exit 1
}

# ---- resolve the data folder -------------------------------------------------
function Resolve-DataDir {
    param([string]$Explicit)
    if ($Explicit) { return $Explicit }
    foreach ($scope in "Process", "User", "Machine") {
        $v = [Environment]::GetEnvironmentVariable("ACCIDENTREPORT_DATA", $scope)
        if ($v) { return $v }
    }
    $drive = if ($env:SystemDrive) { $env:SystemDrive } else { "C:" }
    return "$drive\AccidentReportData"
}

$data = Resolve-DataDir -Explicit $DataDir
if ($data -match "OneDrive|Dropbox|Google Drive|GoogleDrive") {
    Write-Host "[X] Data dir looks cloud-synced: $data" -ForegroundColor Red
    Write-Host "    Cloud sync clients corrupt live SQLite files. Use a plain local path."
    exit 1
}
if (-not (Test-Path $data)) { New-Item -ItemType Directory -Force -Path $data | Out-Null }
$env:ACCIDENTREPORT_DATA = $data

# ---- make sure the port is free ---------------------------------------------
$holder = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
          Select-Object -First 1
if ($holder) {
    $proc = Get-Process -Id $holder.OwningProcess -ErrorAction SilentlyContinue
    $name = if ($proc) { "$($proc.ProcessName) (PID $($proc.Id))" } else { "PID $($holder.OwningProcess)" }
    if ($Force -and $proc) {
        Write-Host "[!] Port $Port held by $name -- stopping it (-Force)." -ForegroundColor Yellow
        Stop-Process -Id $proc.Id -Force
        Start-Sleep -Milliseconds 500
    } else {
        Write-Host "[X] Port $Port is already in use by $name." -ForegroundColor Red
        Write-Host "    Re-run with -Force to take it over, or pick another -Port."
        exit 1
    }
}

Write-Host "[OK] Accident Report starting" -ForegroundColor Green
Write-Host "     data folder : $data"
Write-Host "     listening   : http://0.0.0.0:$Port   (form: http://localhost:$Port/incident)"
Write-Host "     Ctrl+C to stop."

Set-Location $repo
& $venvPy -m waitress --listen=0.0.0.0:$Port --threads=$Threads app:app
