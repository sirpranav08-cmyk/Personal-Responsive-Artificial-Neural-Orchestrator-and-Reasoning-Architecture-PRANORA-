Option Explicit

Dim fso, WshShell, veronicaDir, pyExe, userProfile, i, isStartup, arg
Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")

veronicaDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = veronicaDir

isStartup = False
For Each arg In WScript.Arguments
  If LCase(arg) = "--startup" Or LCase(arg) = "--background" Then
    isStartup = True
  End If
Next

Function IsServerOnline()
  On Error Resume Next
  Dim http
  Set http = CreateObject("WinHttp.WinHttpRequest.5.1")
  http.SetTimeouts 400, 400, 400, 400
  http.Open "GET", "http://127.0.0.1:8765/api/health", False
  http.Send
  IsServerOnline = (Err.Number = 0 And http.Status = 200)
  On Error GoTo 0
End Function

Function FindPython()
  Dim envPy, candidate, candidates(3)
  envPy = WshShell.ExpandEnvironmentStrings("%VERONICA_PYTHON%")
  If envPy <> "" And envPy <> "%VERONICA_PYTHON%" Then
    FindPython = envPy
    Exit Function
  End If

  userProfile = WshShell.ExpandEnvironmentStrings("%USERPROFILE%")
  candidates(0) = userProfile & "\anaconda3\envs\ai\python.exe"
  candidates(1) = userProfile & "\miniconda3\envs\ai\python.exe"
  candidates(2) = "C:\ProgramData\anaconda3\envs\ai\python.exe"
  candidates(3) = "C:\ProgramData\miniconda3\envs\ai\python.exe"

  For Each candidate In candidates
    If fso.FileExists(candidate) Then
      FindPython = candidate
      Exit Function
    End If
  Next

  FindPython = "python"
End Function

pyExe = FindPython()

' Ensure Ollama is started silently if installed and not already listening on 11434
On Error Resume Next
Dim ollamaCheck
Set ollamaCheck = CreateObject("WinHttp.WinHttpRequest.5.1")
ollamaCheck.SetTimeouts 300, 300, 300, 300
ollamaCheck.Open "GET", "http://127.0.0.1:11434/api/tags", False
ollamaCheck.Send
If Err.Number <> 0 Or ollamaCheck.Status <> 200 Then
  WshShell.Run "cmd /c where ollama >nul 2>&1 && start /min """" ollama serve", 0, False
End If
On Error GoTo 0

If Not IsServerOnline() Then
  WshShell.Run """" & pyExe & """ -m veronica.server", 0, False
  For i = 1 To 30
    WScript.Sleep 500
    If IsServerOnline() Then Exit For
  Next
End If

' Optionally start the system tray icon and floating status widget silently
If fso.FileExists(veronicaDir & "\tray_icon.py") Then
  WshShell.Run """" & pyExe & """ tray_icon.py", 0, False
End If
If fso.FileExists(veronicaDir & "\status_widget.py") Then
  WshShell.Run """" & pyExe & """ status_widget.py", 0, False
End If

If Not isStartup Then
  WshShell.Run "http://127.0.0.1:8765/", 1, False
End If
