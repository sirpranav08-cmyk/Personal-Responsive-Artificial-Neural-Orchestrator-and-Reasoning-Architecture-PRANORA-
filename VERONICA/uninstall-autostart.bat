@echo off
REM Remove PRANORA / VERONICA from Windows Startup.
setlocal
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\VERONICA-PRANORA.lnk"
if exist "%STARTUP%" (
  del /f /q "%STARTUP%"
  echo [PRANORA] Removed Startup shortcut: %STARTUP%
) else (
  echo [PRANORA] Startup shortcut was not installed.
)
pause
