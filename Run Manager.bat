@echo off
rem Starts the Roster Manager. You can also drag .zip/.7z/.rar files onto this file to install them.
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw "%~dp0ikemen_manager.py" %* & exit /b)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0ikemen_manager.py" %* & exit /b)
where py >nul 2>nul && (py "%~dp0ikemen_manager.py" %* & exit /b)
where python >nul 2>nul && (python "%~dp0ikemen_manager.py" %* & exit /b)
echo Python 3 was not found.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then try again.
pause
