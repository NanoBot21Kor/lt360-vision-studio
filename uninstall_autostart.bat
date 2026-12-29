@echo off
cd /d "%~dp0"
powershell -NoProfile -Command "Start-Process powershell -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%~dp0scripts\uninstall_autostart.ps1\"' -Verb RunAs"
