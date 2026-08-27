@echo off
title I.D.L.E. - Disable Autostart
cd /d "%~dp0"
.venv\Scripts\python.exe -m idle_engine.main --remove-autostart
echo.
pause
