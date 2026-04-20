@echo off
cd /d "%~dp0"
if exist data\background_startup.enabled del /f /q data\background_startup.enabled
echo Background startup disabled.
