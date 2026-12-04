@echo off
rem Kopierar produktionsdatabasen till lager_dev.db (lases bara - produktionen paverkas inte).
cd /d "%~dp0.."
where python >nul 2>nul && set PY=python || set PY=py
%PY% -c "import sqlite3;s=sqlite3.connect('lager.db');d=sqlite3.connect('lager_dev.db');s.backup(d);d.close();s.close();print('Klart: lager_dev.db')"
pause
