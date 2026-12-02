@echo off
setlocal
REM Start_Second_Brain.bat - Avvia llama-server.exe (8081/8082) e FastAPI (http://127.0.0.1:8765)
cd /d "%~dp0"

if not exist "%~dp0runtime\python\python.exe" (
    echo [ERRORE] "%~dp0runtime\python\python.exe" non trovato!
    echo Se stai usando Bottles Flatpak, assicurati che la cartella sia in drive_c o che Bottles abbia i permessi sulla cartella.
    pause
    exit /b 1
)

if not exist "%~dp0runtime\llama\llama-server.exe" (
    echo [AVVISO] "%~dp0runtime\llama\llama-server.exe" non trovato.
)

echo Avvio di Mini Second Brain Windows Portable su http://127.0.0.1:8765 ...
"%~dp0runtime\python\python.exe" "%~dp0win_launcher.py"
if errorlevel 1 (
    echo.
    echo [ERRORE] Il launcher ha restituito un codice di errore.
    pause
)
