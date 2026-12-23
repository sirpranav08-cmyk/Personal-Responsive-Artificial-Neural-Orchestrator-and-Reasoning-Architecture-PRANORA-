@echo off
REM VERONICA — start the unified backend and open the web interface.
setlocal
cd /d "%~dp0"

set "PYEXE="
if defined VERONICA_PYTHON set "PYEXE=%VERONICA_PYTHON%"
if not defined PYEXE if exist "%USERPROFILE%\anaconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "%USERPROFILE%\miniconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\miniconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\anaconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\anaconda3\envs\ai\python.exe"
if not defined PYEXE set "PYEXE=python"

echo Starting VERONICA on http://127.0.0.1:8765
echo Press Ctrl+C to stop.
echo.
REM Start Ollama automatically in background if installed and port 11434 is not listening
set "OLLAMA_EXE="
for %%O in (ollama.exe) do if not "%%~$PATH:O"=="" set "OLLAMA_EXE=%%~$PATH:O"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if defined OLLAMA_EXE (
  powershell -NoProfile -Command "if (-not (Get-NetTCPConnection -LocalPort 11434 -State Listen -ErrorAction SilentlyContinue)) { Start-Process -WindowStyle Hidden '%OLLAMA_EXE%' 'serve' }" >nul 2>&1
)
REM Stop any previous VERONICA server holding port 8765 so we don't hit Errno 10048
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 1 /nobreak >nul
if exist "%~dp0status_widget.py" start /min "" "%PYEXE%" "%~dp0status_widget.py"
if exist "%~dp0tray_icon.py" start /min "" "%PYEXE%" "%~dp0tray_icon.py"
start "" http://127.0.0.1:8765/
"%PYEXE%" -m veronica.server
pause
