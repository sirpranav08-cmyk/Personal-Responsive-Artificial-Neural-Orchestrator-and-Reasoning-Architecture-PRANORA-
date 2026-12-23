@echo off
REM Upgrade & train PRANAV-LLM Pro (8 layers, 384 dim, 512 context -> pranav_pro_best.pt).
setlocal
cd /d "%~dp0"

set "PYEXE="
if defined VERONICA_PYTHON set "PYEXE=%VERONICA_PYTHON%"
if not defined PYEXE if exist "%USERPROFILE%\anaconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "%USERPROFILE%\miniconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\miniconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\anaconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\miniconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\miniconda3\envs\ai\python.exe"
if not defined PYEXE set "PYEXE=python"

echo [PRANAV-LLM] Training 8-layer PRANAV-LLM Pro checkpoint...
"%PYEXE%" -m training.sft.train_pro %*
pause
