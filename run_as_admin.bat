@echo off
rem Restart SysSentinel elevated so it can inspect and fix system processes.
powershell -NoProfile -Command "Start-Process -FilePath '%~dp0run.bat' -Verb RunAs"
