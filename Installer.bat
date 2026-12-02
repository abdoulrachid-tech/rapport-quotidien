@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"
echo === Installation de l'environnement conda "rapport-quotidien" ===
set "CONDA_CMD=conda"
where conda >nul 2>nul
if errorlevel 1 (
  for %%D in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3" "C:\anaconda3" "C:\miniconda3") do (
    if exist "%%~D\condabin\conda.bat" set "CONDA_CMD=%%~D\condabin\conda.bat"
  )
)
call "%CONDA_CMD%" env list | findstr /b /c:"rapport-quotidien " >nul
if errorlevel 1 (
  call "%CONDA_CMD%" env create -f environment.yml
) else (
  call "%CONDA_CMD%" env update -n rapport-quotidien -f environment.yml --prune
)
if errorlevel 1 (
  echo [ERREUR] Echec de l'installation. Ouvrez "Anaconda Prompt" et lancez : conda env create -f environment.yml
  pause & exit /b 1
)
if not exist .env copy .env.example .env >nul
call scripts\activer_conda.bat || (pause & exit /b 1)
echo === Verification ===
python -m pytest -q tests && python launcher.py --selftest
echo.
echo Installation terminee. Renseignez .env (GITHUB_TOKEN, GEMINI_API_KEY, ANON_SALT) puis lancez Lancer_application.bat
pause
