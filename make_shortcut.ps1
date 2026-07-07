<#
  make_shortcut.ps1 -- create the desktop shortcut(s). No admin required, so
  double-clicking the resulting shortcut never triggers UAC.

  Creates on the Desktop:
    "Start Accident Report.lnk"  -> runs boot.ps1 (start the app + open browser)
    "Accident Report.url"        -> (only with -OpenReport) direct link to the form

  Icon: assets\accident-report.ico if present (the white first-aid tile with the
  red cross), else fall back to powershell.exe's own icon -- the same Resolve-Icon
  fallback the Bay Tracker uses.

  setup.ps1 calls this at the end of EVERY install, which is what makes "the
  desktop shortcut is added automatically" true.
#>
[CmdletBinding()]
param(
    [int]$Port = 5055,
    [switch]$OpenReport       # also drop a direct "Accident Report.url" to the form
)

$ErrorActionPreference = "Stop"
$repo = $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$ps = Join-Path $env:WINDIR "System32\WindowsPowerShell\v1.0\powershell.exe"

function Resolve-Icon {
    # Prefer our bundled .ico; otherwise use powershell.exe's icon (index 0).
    $ico = Join-Path $repo "assets\accident-report.ico"
    if (Test-Path $ico) { return $ico }
    return "$ps,0"
}

$iconLocation = Resolve-Icon
$boot = Join-Path $repo "boot.ps1"

# ---- "Start Accident Report" shortcut ---------------------------------------
$wsh = New-Object -ComObject WScript.Shell
$lnkPath = Join-Path $desktop "Start Accident Report.lnk"
$lnk = $wsh.CreateShortcut($lnkPath)
$lnk.TargetPath = $ps
# -WindowStyle Hidden: boot.ps1's own console stays out of the way; the app runs
# in its own minimized window (foreground path) or as the service.
$lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$boot`" -Port $Port"
$lnk.WorkingDirectory = $repo
$lnk.IconLocation = $iconLocation
$lnk.Description = "Start the Accident Report app and open the incident form"
$lnk.WindowStyle = 7          # 7 = minimized launcher window
$lnk.Save()
Write-Host "[OK] Desktop shortcut: $lnkPath" -ForegroundColor Green
Write-Host "     icon: $iconLocation"

# ---- optional direct "Accident Report.url" ----------------------------------
if ($OpenReport) {
    $urlPath = Join-Path $desktop "Accident Report.url"
    $ico = Join-Path $repo "assets\accident-report.ico"
    $lines = @("[InternetShortcut]", "URL=http://localhost:$Port/incident")
    if (Test-Path $ico) { $lines += "IconFile=$ico"; $lines += "IconIndex=0" }
    Set-Content -Path $urlPath -Value $lines -Encoding ASCII
    Write-Host "[OK] Desktop link:     $urlPath" -ForegroundColor Green
}
