@echo off
title I.D.L.E. - Install Terminal Commands
cd /d "%~dp0"
.venv\Scripts\python.exe -m idle_engine.main --install-cli
echo.
pause
