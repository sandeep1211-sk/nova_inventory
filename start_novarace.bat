@echo off
REM NovaRace Inventory - Manual Hidden Launcher (no black CMD window)
cd /d "C:\Users\sande\OneDrive\Pictures\Documents\Default Project\novarace_inventory"
if exist "venv\Scripts\pythonw.exe" (
  start "" /B "venv\Scripts\pythonw.exe" "app.py"
) else (
  start "" /B pythonw.exe "app.py"
)
exit
