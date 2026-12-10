@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import flask, openpyxl" >nul 2>&1
if errorlevel 1 (
  echo Installing required packages ...
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Package installation failed. Check Python and your network, then retry.
    pause
    exit /b 1
  )
)
echo.
echo   Match Management System - Public Entry
echo   One backend + tunnel: local / LAN / public share the same data
echo   Default: Cloudflare temporary tunnel
echo   Fixed URL: start-public.cmd --tunnel ngrok
echo.
"%PY%" backend\public_tunnel.py %*
pause
