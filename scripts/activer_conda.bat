@echo off
rem Active l'environnement conda "rapport-quotidien" (Anaconda ou Miniconda), meme hors "Anaconda Prompt".
set "RQ_ENV=rapport-quotidien"
if /i "%CONDA_DEFAULT_ENV%"=="%RQ_ENV%" goto :verifier
call conda activate %RQ_ENV% >nul 2>nul
if /i "%CONDA_DEFAULT_ENV%"=="%RQ_ENV%" goto :verifier
for %%D in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3" "C:\anaconda3" "C:\miniconda3") do (
  if exist "%%~D\Scripts\activate.bat" (
    call "%%~D\Scripts\activate.bat" %RQ_ENV% >nul 2>nul
    if /i "!CONDA_DEFAULT_ENV!"=="%RQ_ENV%" goto :verifier
    if /i "%CONDA_DEFAULT_ENV%"=="%RQ_ENV%" goto :verifier
  )
)
:verifier
python -c "import pandas, reportlab, yaml" >nul 2>nul
if errorlevel 1 (
  echo [ERREUR] Environnement conda "%RQ_ENV%" introuvable ou incomplet.
  echo          Lancez d'abord Installer.bat ^(ou : conda env create -f environment.yml^).
  exit /b 1
)
exit /b 0
