@echo off
title I.D.L.E. - Uninstall Terminal Commands
cd /d "%~dp0"
.venv\Scripts\python.exe -m idle_engine.main --uninstall-cli
echo.
pause
