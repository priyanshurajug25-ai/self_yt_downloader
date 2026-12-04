Set shell = CreateObject("WScript.Shell")
Set files = CreateObject("Scripting.FileSystemObject")
app = files.BuildPath(files.GetParentFolderName(WScript.ScriptFullName), "yt_download.pyw")

On Error Resume Next
shell.Run "pythonw.exe """ & app & """", 0, False
If Err.Number <> 0 Then
    MsgBox "Python could not be started. Install Python 3 with Tkinter, then try again.", 16, "YT Download"
End If
