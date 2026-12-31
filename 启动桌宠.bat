@echo off
setlocal
cd /d "%~dp0"
if exist "C:\Python314\pythonw.exe" (
  start "" "C:\Python314\pythonw.exe" -X utf8 "%~dp0app_qt\qt_pet.py"
) else (
  start "" pythonw -X utf8 "%~dp0app_qt\qt_pet.py"
)
exit /b 0
