tools/ -- vendored native helpers
=================================

nssm.exe (optional -- only needed for the auto-start Windows service)
---------------------------------------------------------------------
setup.ps1 -InstallService uses NSSM (the Non-Sucking Service Manager) to run
the Accident Report app as a Windows service that starts on boot.

To enable it:

  1. Download NSSM from https://nssm.cc/download (the "nssm 2.24" release zip).
  2. From the zip, copy the win64 build's nssm.exe:
         nssm-2.24\win64\nssm.exe
     into THIS folder so the path is:
         tools\nssm.exe
  3. Run an ELEVATED PowerShell (Run as administrator) and:
         powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallService -OpenFirewall

What setup.ps1 does with it:
  nssm install AccidentReport <venvPy> -m waitress --listen=0.0.0.0:5055 --threads=8 app:app
  nssm set     AccidentReport AppDirectory        <repo>
  nssm set     AccidentReport AppEnvironmentExtra ACCIDENTREPORT_DATA=<data dir>
  nssm set     AccidentReport Start               SERVICE_AUTO_START
  nssm start   AccidentReport

Without nssm.exe:
  The no-admin FOREGROUND install still works fully -- the desktop shortcut runs
  boot.ps1, which launches the app on demand. It just will not auto-start on
  reboot. That is the expected fallback on locked-down PCs.

NOTE: nssm.exe is intentionally NOT committed to this repo (it is a third-party
binary). Vendor it per the steps above on the machine that needs the service.
