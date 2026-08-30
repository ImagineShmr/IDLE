# <IDLE_CLI_INTEGRATION_START>
# I.D.L.E. - Intelligent Digital Launch Engine CLI Integration
function idle {
    if ($args.Count -eq 0) {
        & "C:\ProjectDevelopment\IDLE\start_idle.bat"
    } else {
        & "C:\ProjectDevelopment\IDLE\.venv\Scripts\python.exe" -m idle_engine.main @args
    }
}
function start-idle {
    if ($args.Count -eq 0) {
        & "C:\ProjectDevelopment\IDLE\start_idle.bat"
    } else {
        & "C:\ProjectDevelopment\IDLE\.venv\Scripts\python.exe" -m idle_engine.main @args
    }
}
function idlex {
    if ($args.Count -eq 0) {
        & "C:\ProjectDevelopment\IDLE\start_idle.bat"
    } else {
        & "C:\ProjectDevelopment\IDLE\.venv\Scripts\python.exe" -m idle_engine.main @args
    }
}
function idle-engine {
    if ($args.Count -eq 0) {
        & "C:\ProjectDevelopment\IDLE\start_idle.bat"
    } else {
        & "C:\ProjectDevelopment\IDLE\.venv\Scripts\python.exe" -m idle_engine.main @args
    }
}
# <IDLE_CLI_INTEGRATION_END>
