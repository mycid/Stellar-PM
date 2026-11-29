@echo off
rem Starts Stellar PM on this computer and opens it in your browser.
cd /d "%~dp0"
python stellar_server.py
if errorlevel 1 pause
