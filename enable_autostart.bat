@echo off
title I.D.L.E. - Enable Autostart
cd /d "%~dp0"
.venv\Scripts\python.exe -m idle_engine.main --autostart
echo.
pause
