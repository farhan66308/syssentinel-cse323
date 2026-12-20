@echo off
rem Runs the end-to-end self-test (about 4 minutes) and writes results\SELFTEST.md
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call run.bat >nul
.venv\Scripts\python.exe tools\selftest.py
echo.
echo Results saved in results\SELFTEST.md and results\selftest.json
pause
