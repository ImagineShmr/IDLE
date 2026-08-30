@echo off
setlocal
set "IDLE_ROOT=C:\ProjectDevelopment\IDLE"
cd /d "%IDLE_ROOT%"
if "%~1"=="" (
    "%IDLE_ROOT%\.venv\Scripts\python.exe" -m idle_engine.main --hud
) else (
    "%IDLE_ROOT%\.venv\Scripts\python.exe" -m idle_engine.main %*
)
