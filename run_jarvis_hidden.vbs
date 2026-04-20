Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
scriptDir = fs.GetParentFolderName(WScript.ScriptFullName)
flagPath = fs.BuildPath(scriptDir, "data\background_startup.enabled")

If Not fs.FileExists(flagPath) Then
    WScript.Quit 0
End If

command = "cmd /c cd /d """ & scriptDir & """ && start """" /b pythonw main.py"
shell.Run command, 0, False
