@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "Start-Process pyw -ArgumentList 'app.py --open-editor' -WorkingDirectory '%~dp0' -Verb RunAs"
