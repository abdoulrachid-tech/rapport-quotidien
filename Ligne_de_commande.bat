@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
call scripts\activer_conda.bat || (pause & exit /b 1)
echo Environnement "rapport-quotidien" actif. Exemples :
echo   python -m src.run_daily --days 7 --mode both
echo   python -m src.history runs        ^|  python -m src.history progres
echo   python -m src.evaluation.human_eval --rate A
echo   python launcher.py --help
cmd /k
