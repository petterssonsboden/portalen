@echo off
rem Aterstaller databasen fran en sakerhetskopia. STANG APPEN FORST.
rem Anvandning: dra en fil fran mappen backup till den har filen, eller skriv:  aterstall_sakerhetskopia.bat backup\lager_2026-12-04_0230.db
cd /d "%~dp0.."
if "%~1"=="" (echo Ange vilken kopia som ska aterstallas. & dir /b backup\lager_*.db & pause & exit /b 1)
where python >nul 2>nul && (python server.py --restore "%~1") || (py server.py --restore "%~1")
pause
