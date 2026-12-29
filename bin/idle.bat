@echo off
setlocal
for %%I in ("%~dp0..") do set "IDLE_ROOT=%%~fI"
if "%~1"=="" (
    "%IDLE_ROOT%\bin\idle-engine.exe" --hud
) else (
    "%IDLE_ROOT%\bin\idle-engine.exe" %*
)