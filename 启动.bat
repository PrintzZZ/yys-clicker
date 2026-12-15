@echo off
chcp 936 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 阴阳师点击助手

rem ============ 0. 提权（游戏是管理员运行时必须） ============
net session >nul 2>&1
if not errorlevel 1 goto :have_admin
echo 正在请求管理员权限...
powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if not errorlevel 1 exit /b 0
echo.
echo [提示] 没拿到管理员权限，继续以普通权限启动。
echo        如果游戏是管理员运行，请右键本文件，选择“以管理员身份运行”。
echo.
:have_admin

rem ============ 1. 找解释器 ============
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if defined PY goto :got_py
if not exist "%~dp0python\python.exe" goto :scan_others
set "PY=%~dp0python\python.exe"
goto :got_py

:scan_others
for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do if not defined PY if exist "%%~fD\python.exe" set "PY=%%~fD\python.exe"
if defined PY goto :got_py
for /f "delims=" %%P in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do if not defined PY set "PY=%%P"
if defined PY goto :got_py
for /f "delims=" %%P in ('python -c "import sys;print(sys.executable)" 2^>nul') do if not defined PY set "PY=%%P"
if defined PY goto :got_py

echo.
echo [错误] 没找到可用的 Python。
echo        请到 python.org 安装 Python 3.10+，安装时勾选 "Add python.exe to PATH"。
echo.
pause
exit /b 1

rem ============ 2. 检查依赖 ============
:got_py
echo 使用解释器：%PY%
echo.
"%PY%" -c "import PySide6, cv2, mss, numpy" >nul 2>nul
if not errorlevel 1 goto :run
echo 首次运行，正在安装依赖（约 100MB，请保持联网）...
echo.
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto :pip_fail
echo.
goto :run

:pip_fail
echo.
echo [错误] 依赖安装失败。可手动执行下面这行：
echo        "%PY%" -m pip install -r requirements.txt
echo.
pause
exit /b 1

rem ============ 3. 启动 ============
:run
"%PY%" main.py
if errorlevel 1 goto :crashed
exit /b 0

:crashed
echo.
echo 程序异常退出，把上面的报错发我。
pause
exit /b 1
