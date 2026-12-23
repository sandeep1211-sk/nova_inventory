' NovaRace Inventory - Hidden Auto-Start Launcher (runs at Windows logon)
Option Explicit
Dim shell, fso, proj, pyw, app
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

proj = "C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory"
pyw = proj & "\venv\Scripts\pythonw.exe"
app = proj & "\app.py"

If Not fso.FileExists(pyw) Then pyw = "pythonw.exe"

shell.CurrentDirectory = proj
' 0 = hidden window, False = do not wait (returns immediately)
shell.Run """" & pyw & """ """ & app & """", 0, False
