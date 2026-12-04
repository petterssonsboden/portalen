@echo off
rem Skapar en schemalagd aktivitet i Windows som startar Petterssons 4.0 nar du loggar in.
rem Kor den har filen sjalv (dubbelklicka). Ta bort med avinstallera_autostart.bat.
schtasks /Create /TN "Petterssons 4.0" /TR "\"%~dp0kor_server.bat\"" /SC ONLOGON /RL LIMITED /F
if %errorlevel%==0 (echo Klart - appen startar automatiskt vid inloggning.) else (echo Det gick inte att skapa aktiviteten.)
pause
