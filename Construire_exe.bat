@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
call scripts\activer_conda.bat || (pause & exit /b 1)
python -m pip install -r requirements-build.txt || (pause & exit /b 1)
python build_exe.py || (pause & exit /b 1)
echo === Verification de l'executable ===
dist\RapportQuotidien\RapportQuotidien.exe --selftest
pause
