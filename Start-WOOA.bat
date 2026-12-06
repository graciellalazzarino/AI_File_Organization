@echo off
rem Double-click to open WOOA in your browser. Close this window (or press Ctrl+C) to stop it.
cd /d "%~dp0"
title WOOA (close this window to stop)

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Run Setup-WOOA.bat first.
  pause
  exit /b 1
)

%PY% -c "import psutil, pydantic, pypdf, docx, charset_normalizer" 2>nul
if errorlevel 1 (
  echo WOOA's packages are not installed yet. Run Setup-WOOA.bat first.
  pause
  exit /b 1
)

echo Starting WOOA... your browser will open at http://127.0.0.1:8765/
echo Keep this window open while you use WOOA. Close it to stop.
echo.
%PY% -m wooa serve %*
pause
