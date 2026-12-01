@echo off
title Stop HelloGitHubTheme Server
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

echo Stopping any server listening on 127.0.0.1:8888 ...
set "FOUND="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr /c:":8888" ^| findstr /c:"LISTENING"') do (
    set "FOUND=1"
    echo   Killing PID %%a ...
    taskkill /f /pid %%a >nul 2>&1
)

if not defined FOUND (
    echo [提示] 没有发现监听 8888 的进程，服务可能已经停止了。
) else (
    echo Done.
)
if /i not "%~1"=="-q" pause
