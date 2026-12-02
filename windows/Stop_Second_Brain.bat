@echo off
setlocal
cd /d "%~dp0"
echo Arresto di Mini Second Brain in corso...
if exist "%~dp0processed\.launcher.pid" (
    set /p LAUNCHER_PID=<"%~dp0processed\.launcher.pid"
    if not "%LAUNCHER_PID%"=="" (
        taskkill /F /PID %LAUNCHER_PID% /T >nul 2>&1
    )
    del /f /q "%~dp0processed\.launcher.pid" >nul 2>&1
) else (
    taskkill /F /IM python.exe >nul 2>&1
)
taskkill /F /IM llama-server.exe >nul 2>&1
echo Mini Second Brain arrestato.
