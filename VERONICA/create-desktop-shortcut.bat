@echo off
setlocal
set "VERONICA_DIR=%~dp0"
if "%VERONICA_DIR:~-1%"=="\" set "VERONICA_DIR=%VERONICA_DIR:~0,-1%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $desktop = [Environment]::GetFolderPath('Desktop'); $link = Join-Path $desktop 'VERONICA.lnk'; $sc = $ws.CreateShortcut($link); $q = [char]34; $sc.TargetPath = Join-Path $env:SystemRoot 'System32\wscript.exe'; $sc.Arguments = $q + (Join-Path $env:VERONICA_DIR 'start-veronica-silent.vbs') + $q; $sc.WorkingDirectory = $env:VERONICA_DIR; $sc.Description = 'Launch VERONICA (PRANORA AI Assistant)'; $sc.IconLocation = (Join-Path $env:SystemRoot 'System32\SHELL32.dll') + ',13'; $sc.Save(); Write-Host ('Created desktop shortcut: ' + $link)"

if %errorlevel% neq 0 (
  echo Failed to create desktop shortcut.
)
pause
