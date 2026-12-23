@echo off
REM Fine-tune PRANAV-LLM into the ULTRON persona checkpoint (pranav_ultron_best.pt).
setlocal
cd /d "%~dp0"

set "PYEXE="
if defined VERONICA_PYTHON set "PYEXE=%VERONICA_PYTHON%"
if not defined PYEXE if exist "%USERPROFILE%\anaconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "%USERPROFILE%\miniconda3\envs\ai\python.exe" set "PYEXE=%USERPROFILE%\miniconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\anaconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\anaconda3\envs\ai\python.exe"
if not defined PYEXE if exist "C:\ProgramData\miniconda3\envs\ai\python.exe" set "PYEXE=C:\ProgramData\miniconda3\envs\ai\python.exe"
if not defined PYEXE set "PYEXE=python"

echo [PRANAV-LLM] Fine-tuning ULTRON persona checkpoint...
"%PYEXE%" -m training.sft.train_ultron %*
pause
