@echo off
cd /d "%~dp0"
title Lagersaldo
where python >nul 2>nul && (python server.py %*) || (py server.py %*)
pause
