@echo off
cd /d "%~dp0"
if not exist data mkdir data
type nul > data\background_startup.enabled
echo Background startup enabled.
