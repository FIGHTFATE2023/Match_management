@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="

rem 1) Anaconda（本机已确认带 tkinter）
if exist "C:\anaconda3\python.exe" (
  "C:\anaconda3\python.exe" -c "import tkinter" >nul 2>&1
  if not errorlevel 1 set "PY=C:\anaconda3\python.exe"
)

rem 2) 常见 CPython 安装路径
if not defined PY (
  for %%P in (
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
    "C:\Python311\python.exe"
  ) do (
    if exist %%P (
      %%P -c "import tkinter" >nul 2>&1
      if not errorlevel 1 set "PY=%%P"
    )
  )
)

if not defined PY (
  echo.
  echo   [错误] 未找到带 tkinter 的 Python。
  echo   本程序需要标准 CPython（Anaconda 或 python.org 安装版）。
  echo   请安装后重新运行，或把 Python 路径加入 PATH。
  echo.
  pause
  exit /b 1
)

echo   使用 Python: %PY%
"%PY%" "tools\configure_event.py"
if errorlevel 1 (
  echo.
  echo   配置程序异常退出。
  pause
)
