@echo off
rem Utvecklingsmiljo: egen databas (lager_dev.db), port 8090, Fortnox-skrivning och e-post till kunder sparrade.
rem For att lasa fran Fortnox i utvecklingsmiljon: set PS_FORTNOX_READ=1  (skrivning ar alltid sparrad).
cd /d "%~dp0.."
set PS_ENV=utveckling
set LAGER_DB=%~dp0..\lager_dev.db
set LAGER_PORT=8090
title Petterssons 4.0 - UTVECKLING
where python >nul 2>nul && (python server.py %*) || (py server.py %*)
pause
