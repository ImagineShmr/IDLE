@echo off
title I.D.L.E. - Mission Control
cd /d "%~dp0"
echo Starting I.D.L.E. Web Mission Control...
.venv\Scripts\python.exe -m idle_engine.main --web
pause
