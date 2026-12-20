@echo off
rem Optional: build a standalone SysSentinel.exe (no Python needed to run it).
cd /d "%~dp0"
call run.bat >nul 2>nul
.venv\Scripts\python.exe -m pip install pyinstaller
.venv\Scripts\python.exe -m PyInstaller --noconfirm --windowed --name SysSentinel --collect-submodules syssentinel launcher.py
echo Built dist\SysSentinel\SysSentinel.exe
pause
