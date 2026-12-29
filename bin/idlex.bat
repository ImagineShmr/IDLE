@echo off
setlocal
set "IDLE_ROOT=C:\ProjectDevelopment\IDLE"
if "%~1"=="" (
    "%IDLE_ROOT%\bin\idle-engine.exe" --hud
) else (
    "%IDLE_ROOT%\bin\idle-engine.exe" %*
)
