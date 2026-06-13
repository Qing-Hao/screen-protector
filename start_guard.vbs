' Launches the guard hidden in the background (no console window).
' Double-click this file, or point a Task Scheduler logon task at it.
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
shell.Run "pythonw guard.py", 0, False
