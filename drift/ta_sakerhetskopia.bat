@echo off
cd /d "%~dp0.."
where python >nul 2>nul && (python server.py --backup-now) || (py server.py --backup-now)
pause
