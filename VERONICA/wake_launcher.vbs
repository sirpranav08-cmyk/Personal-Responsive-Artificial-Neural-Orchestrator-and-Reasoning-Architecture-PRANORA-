Option Explicit
Dim fso, WshShell, veronicaDir
Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")
veronicaDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = veronicaDir
WshShell.Run """" & veronicaDir & "\start-veronica-silent.vbs"" --startup", 0, False
