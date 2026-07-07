<#
  boot.ps1 -- the "Start Accident Report" desktop button.

  This is what the desktop shortcut runs. It:
    1. If the AccidentReport Windows service is installed, starts it (no admin
       needed to start an already-installed service).
    2. Otherwise launches the app in the foreground via start.ps1 (a minimized
       window you can close to stop it).
    3. Waits for /healthz to answer, then opens the report form IN A NORMAL
       BROWSER WINDOW.

  DELIBERATE: we open the operator's DEFAULT browser in its own NEW window,
  sized to fit the form (see $FormWindowWidth/$FormWindowHeight below) instead
  of full screen or reusing whatever window was already open. Still an
  ordinary browser window with address bar and tabs -- no --kiosk, no
  --start-fullscreen, no --app mode. Falls back to Start-Process (whatever the
  OS does by default) if the default browser isn't a recognized Chromium or
  Firefox build.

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

# The form's content tops out at 680px (see .ir-wrap max-width in app.css) plus
# 24px padding each side = 728px -- 760 gives it a little breathing room without
# wasting screen space. Height defaults to tall enough to show most of the form
# without scrolling on a normal monitor, but is clamped below to whatever the
# actual screen supports (a 940px request on an 864px-tall display would
# otherwise get silently reduced by Windows anyway).
$FormWindowWidth = 760
$FormWindowHeight = 940
try {
    Add-Type -AssemblyName System.Windows.Forms
    $workArea = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    if ($FormWindowWidth -gt $workArea.Width) { $FormWindowWidth = $workArea.Width - 20 }
    if ($FormWindowHeight -gt $workArea.Height) { $FormWindowHeight = $workArea.Height - 20 }
} catch { }

# Substring the browser puts in the window title once the form has loaded
# (see incident.html's {% block title %}Report an Incident{% endblock %}).
$FormWindowTitleHint = "Report an Incident"

Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Collections.Generic;
public class BootWinApi {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    public static List<IntPtr> FindByTitle(string substr) {
        var found = new List<IntPtr>();
        EnumWindows((hWnd, lParam) => {
            if (IsWindowVisible(hWnd)) {
                var sb = new StringBuilder(256);
                GetWindowText(hWnd, sb, 256);
                if (sb.ToString().IndexOf(substr, StringComparison.OrdinalIgnoreCase) >= 0) found.Add(hWnd);
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@

function Get-DefaultBrowserCommand {
    # Resolve the user's actual default browser (not assumed to be Edge/Chrome).
    try {
        $assoc = Get-ItemProperty -Path "HKCU:\SOFTWARE\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice" -ErrorAction Stop
        $progId = $assoc.ProgId
        if (-not $progId) { return $null }
        $cmd = (Get-ItemProperty -Path "Registry::HKEY_CLASSES_ROOT\$progId\shell\open\command" -ErrorAction Stop).'(default)'
        return $cmd
    } catch { return $null }
}

function Set-WindowSize {
    param([IntPtr]$Handle, [int]$Width, [int]$Height)
    $SW_RESTORE = 9
    $SWP_NOMOVE = 0x2
    $SWP_NOZORDER = 0x4
    [BootWinApi]::ShowWindow($Handle, $SW_RESTORE) | Out-Null
    [BootWinApi]::SetWindowPos($Handle, [IntPtr]::Zero, 0, 0, $Width, $Height, $SWP_NOMOVE -bor $SWP_NOZORDER) | Out-Null
}

function Open-FormWindow {
    param([string]$Url)
    $before = [BootWinApi]::FindByTitle($FormWindowTitleHint)

    $cmdLine = Get-DefaultBrowserCommand
    $exe = $null
    if ($cmdLine -match '^"([^"]+)"') { $exe = $Matches[1] }
    elseif ($cmdLine -match '^(\S+)') { $exe = $Matches[1] }

    $launched = $false
    if ($exe -and (Test-Path $exe)) {
        $name = [IO.Path]::GetFileNameWithoutExtension($exe).ToLower()
        # DELIBERATE: --new-window / -new-window (not --app / --kiosk) -- forces a
        # separate window instead of a tab in whatever window is already open, but
        # it's still an ordinary browser window with an address bar and tabs.
        if (@("chrome", "msedge", "brave", "vivaldi", "opera", "chromium") -contains $name) {
            Start-Process -FilePath $exe -ArgumentList @("--new-window", $Url) | Out-Null
            $launched = $true
        } elseif ($name -eq "firefox") {
            Start-Process -FilePath $exe -ArgumentList @("-new-window", $Url) | Out-Null
            $launched = $true
        }
    }
    if (-not $launched) { Start-Process $Url | Out-Null; $launched = $true }

    # Force the size via the OS window handle, NOT a --window-size/-width/-height
    # flag: those flags are only honored when the browser starts a brand-new
    # process. Brave/Chrome/Edge/Firefox are single-instance -- if one is already
    # running, our launch just forwards the URL to it over IPC and the sizing
    # flags are silently ignored (confirmed: --window-size=760,940 on an
    # already-running Brave produced a 790x429 window, not 760x940).
    $deadline = (Get-Date).AddSeconds(8)
    while ((Get-Date) -lt $deadline) {
        $new = [BootWinApi]::FindByTitle($FormWindowTitleHint) | Where-Object { $before -notcontains $_ }
        if ($new) {
            Set-WindowSize -Handle ($new | Select-Object -First 1) -Width $FormWindowWidth -Height $FormWindowHeight
            return $true
        }
        Start-Sleep -Milliseconds 300
    }
    return $launched
}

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
    # New, appropriately-sized window -- NOT full screen/kiosk. Falls back to
    # however the OS normally opens a link if the default browser isn't a
    # recognized Chromium/Firefox build (still an ordinary window either way).
    if (Open-FormWindow -Url $form) {
        Write-Host "     Opened $form in a new $FormWindowWidth`x$FormWindowHeight browser window."
    } else {
        Start-Process $form
        Write-Host "     Opened $form in your browser."
    }
}
