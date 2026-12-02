@echo off
rem Cree (ou remplace) une tache Windows qui genere le rapport chaque matin a 07:00.
cd /d "%~dp0"
set "HEURE=07:00"
if not "%~1"=="" set "HEURE=%~1"
schtasks /Create /F /SC DAILY /ST %HEURE% /TN "RapportQuotidien_Tache" /TR "\"%~dp0Rapport_quotidien.bat\""
if errorlevel 1 (echo [ERREUR] Creation de la tache impossible. & pause & exit /b 1)
echo Tache "RapportQuotidien_Tache" planifiee chaque jour a %HEURE%.
echo Verifier : schtasks /Query /TN RapportQuotidien_Tache    Supprimer : schtasks /Delete /TN RapportQuotidien_Tache /F
echo Lancer tout de suite : schtasks /Run /TN RapportQuotidien_Tache
pause
