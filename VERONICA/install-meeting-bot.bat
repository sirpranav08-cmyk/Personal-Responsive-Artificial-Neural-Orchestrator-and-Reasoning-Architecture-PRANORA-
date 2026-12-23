@echo off
REM Install Playwright into the VERONICA/ai Python environment with slow-network retry protection.
setlocal
cd /d "%~dp0"

set "PYEXE="
if defined VERONICA_PYTHON set "PYEXE=%VERONICA_PYTHON%"
if not defined PYEXE if exist "%USERPROFILE%\anaconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "%USERPROFILE%\miniconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\miniconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\anaconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\miniconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\miniconda3\envs\ai\python.exe"
if not defined PYEXE set "PYEXE=python"

echo [VERONICA] Using Python: %PYEXE%
echo [VERONICA] Installing playwright cleanly (with retries)...
"%PYEXE%" -m pip install --no-cache-dir --retries 10 --default-timeout=180 playwright
if errorlevel 1 (
  echo [VERONICA] Playwright pip install failed. Check network and retry.
  pause
  exit /b 1
)

echo [VERONICA] Note: VERONICA can use your installed Chrome/Edge automatically.
echo [VERONICA] Optionally installing Playwright Chromium browser (you can skip Ctrl+C if using Chrome)...
"%PYEXE%" -m playwright install chromium
pause
