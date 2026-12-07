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
start "" http://127.0.0.1:8765/
"%PYEXE%" -m veronica.server
pause
