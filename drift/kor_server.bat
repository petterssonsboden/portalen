@echo off
rem Startar Petterssons 4.0 och startar om den efter stopp eller omstart (10s mellan forsok)
rem Allt som skrivs ut sparas aven i logs\app.log.
cd /d "%~dp0.."
title Petterssons 4.0
set PS_SUPERVISED=1
:loop
where python >nul 2>nul && (python server.py %*) || (py server.py %*)
echo Programmet stannade %date% %time% - startar om om 10 sekunder (Ctrl+C for att avbryta)
timeout /t 10 /nobreak >nul
goto loop
