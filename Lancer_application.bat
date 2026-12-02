@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
call scripts\activer_conda.bat || (pause & exit /b 1)
python launcher.py
pause
