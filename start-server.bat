@echo off
setlocal EnableExtensions EnableDelayedExpansion
title HelloGitHubTheme Server (127.0.0.1:8888)
cd /d "%~dp0"

rem ===== 端口占用检查：已在运行就不要重复启动 =====
netstat -ano | findstr /r /c:":8888 .*LISTENING" >nul 2>&1
if !errorlevel!==0 (
    echo [提示] 8888 端口已经在监听，服务可能已经在运行了。
    echo         浏览器打开 http://127.0.0.1:8888 即可；要重启请先运行 stop-server.bat。
    echo.
    pause
    exit /b 0
)

rem ===== 定位真实 Python（跳过 Microsoft Store 的 WindowsApps 占位符）=====
set "PYEXE="

rem 1) py 启动器（官方 Python 安装时通常自带）
py -3 -c "import sys" >nul 2>&1
if !errorlevel!==0 set "PYEXE=py -3"

rem 2) PATH 中的 python.exe，排除 WindowsApps 占位符
if not defined PYEXE (
    for /f "delims=" %%P in ('where python 2^>nul') do (
        echo %%P | findstr /i /c:"WindowsApps" >nul
        if !errorlevel!==1 if not defined PYEXE set "PYEXE=%%P"
    )
)

rem 3) WorkBuddy 内置 Python（版本无关）
if not defined PYEXE (
    for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do (
        if exist "%%D\python.exe" if not defined PYEXE set "PYEXE=%%D\python.exe"
    )
)

if not defined PYEXE (
    echo [错误] 未找到可用的 Python。
    echo 请从 python.org 安装 Python，或到 设置 ^> 应用 ^> 高级应用设置 ^> 应用执行别名
    echo 中关闭 python / python3 的 Windows 应用商店别名。
    pause
    exit /b 1
)

echo Python: %PYEXE%
echo Starting HelloGitHubTheme server on http://127.0.0.1:8888 ...
echo Close this window or press Ctrl+C to stop the server.
echo.

if "%PYEXE%"=="py -3" (
    py -3 server.py --host 127.0.0.1 --port 8888
) else (
    "%PYEXE%" server.py --host 127.0.0.1 --port 8888
)
if /i not "%~1"=="-q" pause
