@echo off
rem Keep this file ASCII only: Korean text in a batch file breaks on Korean Windows.
setlocal
cd /d "%~dp0"
title ShopSource Studio
set "PYTHONUTF8=1"
where py >nul 2>&1
if not errorlevel 1 (
  py -3 tools\start.py %*
  goto end
)
python -c "import sys" >nul 2>&1
if not errorlevel 1 (
  python tools\start.py %*
  goto end
)
chcp 65001 >nul
type tools\need_python.txt
:end
echo.
pause
