@echo off
chcp 936 >nul
cd /d "%~dp0.."
title 后台模式探针

net session >nul 2>&1
if not errorlevel 1 goto :run
echo 正在请求管理员权限...
powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
if not errorlevel 1 exit /b 0
echo.
echo 没拿到管理员权限。请右键这个文件，选择“以管理员身份运行”。
echo.
pause
exit /b 1

:run
del "tools\bg_probe_result.txt" >nul 2>&1
echo.
echo 开始探测。游戏窗口会弹到前台约 3 秒，然后自动缩回去。
echo 期间只做鼠标悬停，不会点击。
echo.
".venv\Scripts\python.exe" "tools\bg_probe.py"
echo.
if not exist "tools\bg_probe_result.txt" goto :fail
echo ===== 探测结果 =====
type "tools\bg_probe_result.txt"
echo.
echo ===================
echo 请把这个窗口的截图发给助手，或直接关闭后让助手读取文件。
pause
exit /b 0

:fail
echo 探针没有产出结果，请看上面的报错信息。
pause
exit /b 1
