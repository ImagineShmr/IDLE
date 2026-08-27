@echo off
title I.D.L.E. - Intelligent Digital Launch Engine
cd /d "%~dp0"
echo Starting I.D.L.E. Terminal HUD...
.venv\Scripts\python.exe -m idle_engine.main --hud
pause
