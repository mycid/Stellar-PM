@echo off
rem Installs or updates Stellar PM on this PC (shortcut, reminders at sign-in). No admin rights needed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-StellarPM.ps1" %*
pause
