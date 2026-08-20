Option Explicit

Dim shell, fso, scriptDirectory, projectRoot, runner, command, result
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

scriptDirectory = fso.GetParentFolderName(WScript.ScriptFullName)
projectRoot = fso.GetParentFolderName(scriptDirectory)
runner = fso.BuildPath(scriptDirectory, "run_fast_alert_monitor.ps1")

command = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & runner & """"
result = shell.Run(command, 0, True)
WScript.Quit result
