@echo off
cd /d "%~dp0"
python -B launch.py --open
if errorlevel 1 pause
