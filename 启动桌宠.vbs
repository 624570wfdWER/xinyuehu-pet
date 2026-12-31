' Xinyuehu desktop pet - silent launcher (no console window)
Option Explicit
Dim fso, sh, here, python, script, root
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
root = here

' Find a usable Python (pythonw preferred: no console window)
python = ""
If fso.FileExists("C:\Python314\pythonw.exe") Then
  python = "C:\Python314\pythonw.exe"
ElseIf fso.FileExists("C:\Python314\python.exe") Then
  python = "C:\Python314\python.exe"
Else
  On Error Resume Next
  python = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%") & "\Programs\Python\Python314\pythonw.exe"
  If Not fso.FileExists(python) Then python = "pythonw.exe"
  On Error Goto 0
End If

script = here & "\app_qt\qt_pet.py"
sh.CurrentDirectory = root
sh.Run """" & python & """ -X utf8 """ & script & """", 0, False