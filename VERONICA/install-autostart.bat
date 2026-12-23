@echo off
REM Install PRANORA / VERONICA to Windows Startup so it stays always-on in the background.
setlocal
set "VDIR=%~dp0"
if "%VDIR:~-1%"=="\" set "VDIR=%VDIR:~0,-1%"
set "VBS=%VDIR%\start-veronica-silent.vbs"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\VERONICA-PRANORA.lnk"

powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut('%STARTUP%'); $s.TargetPath = 'wscript.exe'; $s.Arguments = '\"%VBS%\" --startup'; $s.WorkingDirectory = '%VDIR%'; $s.Description = 'PRANORA VERONICA Always-On Assistant'; $s.Save()"

if exist "%STARTUP%" (
  echo [PRANORA] Always-on Windows Startup shortcut installed:
  echo   %STARTUP%
  echo [PRANORA] Starting VERONICA in background now...
  wscript.exe "%VBS%" --startup
) else (
  echo [PRANORA] Failed to create Startup shortcut.
  exit /b 1
)
pause
