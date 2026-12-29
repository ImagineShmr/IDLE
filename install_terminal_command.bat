@echo off
title I.D.L.E. - Install Terminal Commands
set "IDLE_ROOT=%~dp0"
if "%IDLE_ROOT:~-1%"=="\" set "IDLE_ROOT=%IDLE_ROOT:~0,-1%"
"%IDLE_ROOT%\bin\idle-engine.exe" --install-cli
echo.
pause
