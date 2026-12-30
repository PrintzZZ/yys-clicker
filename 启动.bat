@echo off
chcp 936 >nul
setlocal EnableExtensions
cd /d "%~dp0"
title 阴阳师点击助手

rem ===== 0. 提权（游戏是管理员运行时必须有） =====
net session >nul 2>&1
if not errorlevel 1 goto :have_admin
echo 正在请求管理员权限...
powershell -NoProfile -WindowStyle Hidden -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs -WindowStyle Hidden -ErrorAction Stop } catch { exit 1 }"
if not errorlevel 1 exit /b 0
rem 没拿到权限：继续用普通权限启动（界面会提示，后台模式会失效）

:have_admin
rem ===== 1. 找解释器 =====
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

call :say "没有找到可用的 Python。请到 python.org 安装 Python 3.10+，安装时勾选 Add python.exe to PATH。"
exit /b 1

:got_py
set "PYW=%PY:python.exe=pythonw.exe%"
if not exist "%PYW%" set "PYW=%PY%"

rem ===== 2. 检查依赖 =====
"%PY%" -c "import PySide6, cv2, mss, numpy" >nul 2>nul
if not errorlevel 1 goto :launch

call :say "首次运行需要安装依赖（约 100MB）。点确定后开始安装，期间没有窗口，请稍等 1~2 分钟，装完会自动打开。"
if not exist "logs" mkdir "logs"
"%PY%" -m pip install -r "requirements.txt" >> "logs\install.log" 2>&1
if errorlevel 1 goto :deps_fail
goto :launch

:deps_fail
call :say "依赖安装失败。详情见 logs\install.log，或双击 启动.bat 查看屏幕输出。"
exit /b 1

rem ===== 3. 启动（pythonw：没有黑窗口） =====
:launch
start "" "%PYW%" "main.py"
exit /b 0

rem ===== 弹窗提示（没有控制台时也能看到） =====
:say
set "SayMsg=%~1"
powershell -NoProfile -WindowStyle Hidden -Command "Add-Type -AssemblyName PresentationFramework; [void][System.Windows.MessageBox]::Show($env:SayMsg, '阴阳师点击助手')"
exit /b 0
