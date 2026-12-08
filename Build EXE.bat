@echo off
rem Builds a single "Ikemen Roster Manager.exe" (needs internet once to download PyInstaller).
cd /d "%~dp0"
set PY=py
where py >nul 2>nul || set PY=python
%PY% -m pip install --upgrade pyinstaller
%PY% -m PyInstaller --noconfirm --onefile --windowed --name "Ikemen Roster Manager" ikemen_manager.py
echo.
echo Done! Your exe is in the "dist" folder. You can copy it anywhere, e.g. next to Ikemen_GO.exe.
pause
