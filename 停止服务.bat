@echo off
title Stop HelloGitHubTheme Server
echo Stopping any server listening on 127.0.0.1:8080 ...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8080 ^| findstr LISTENING') do taskkill /f /pid %%a
echo Done.
pause
