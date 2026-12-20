@echo off
rem Runs SysSentinel with a visible console so any error is printed here.
rem Also writes syssentinel.log in this folder. Send a screenshot of this window if something is wrong.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Run run.bat once first so the packages get installed.
    pause & exit /b 1
)
echo === Quick check: one sample without the GUI ===
.venv\Scripts\python.exe -X faulthandler -c "import time,psutil,platform;from syssentinel.monitor import Monitor;from syssentinel import winapi;print('Python',platform.python_version(),'psutil',psutil.__version__,'admin',winapi.is_admin());m=Monitor();time.sleep(1);s,r=m.sample();print('CPU %%.0f%%%%  RAM %%.0f%%%%  processes %%d  sample %%.0f ms'%%(s['cpu'],s['mem_percent'],len(r),s['sample_ms']));print('commit' ,s.get('commit_total'));print('errors:',m.errors,m.last_error)"
echo.
echo === Starting the app (close it to see any errors below) ===
.venv\Scripts\python.exe -X faulthandler -m syssentinel
echo.
echo === Last lines of syssentinel.log ===
if exist syssentinel.log powershell -NoProfile -Command "Get-Content syssentinel.log -Tail 40"
pause
