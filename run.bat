@echo off
rem SysSentinel launcher: creates a private virtual environment on first run.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv\Scripts\python.exe (
    echo First run: creating virtual environment and installing packages...
    %PY% -m venv .venv || goto :nopython
    .venv\Scripts\python.exe -m pip install --upgrade pip >nul
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :fail
)
start "" .venv\Scripts\pythonw.exe -m syssentinel
exit /b 0
:nopython
echo Python 3.10+ is required: https://www.python.org/downloads/  (tick "Add python.exe to PATH")
pause & exit /b 1
:fail
echo Package installation failed. Check your internet connection and try again.
pause & exit /b 1
