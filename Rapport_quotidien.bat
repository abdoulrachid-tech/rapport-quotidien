@echo off
rem Rapport du jour precedent (utilise par la tache planifiee). Journal : logs\quotidien.log
setlocal EnableDelayedExpansion
cd /d "%~dp0"
if not exist logs mkdir logs
echo ===== %date% %time% ===== >> logs\quotidien.log
if exist RapportQuotidien.exe (
  RapportQuotidien.exe run --days 1 --mode auto -q >> logs\quotidien.log 2>&1
) else (
  call scripts\activer_conda.bat >> logs\quotidien.log 2>&1 || exit /b 1
  python -m src.run_daily --days 1 --mode auto -q >> logs\quotidien.log 2>&1
)
exit /b %errorlevel%
