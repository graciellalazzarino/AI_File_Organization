@echo off
rem One-time setup for WOOA. Double-click this file.
rem It installs the Python packages WOOA needs. It does not change any of your files.
cd /d "%~dp0"
title WOOA setup
echo.
echo  WOOA - Windows Optimization and Organization Assistant
echo  ------------------------------------------------------
echo  One-time setup: installing the Python packages WOOA needs.
echo.

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython

%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" 2>nul
if errorlevel 1 goto oldpython

%PY% -m pip install --user --upgrade --no-warn-script-location --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto pipfailed

echo.
echo  Setup finished. Double-click Start-WOOA.bat to open WOOA.
echo.
echo  Optional: for AI category suggestions, install Ollama from https://ollama.com
echo  and then run:   ollama pull llama3.2:1b
echo.
pause
exit /b 0

:nopython
echo  Python was not found.
echo  Install Python 3.12 or newer from https://www.python.org/downloads/
echo  (tick "Add python.exe to PATH" during install), then run this file again.
echo.
pause
exit /b 1

:oldpython
echo  WOOA needs Python 3.12 or newer, and it was not found. This is what Windows found:
%PY% --version
echo  Install a newer Python from https://www.python.org/downloads/ and run this file again.
echo.
pause
exit /b 1

:pipfailed
echo.
echo  Installing packages failed. Check your internet connection and run this file again.
echo.
pause
exit /b 1
