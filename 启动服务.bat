@echo off
title HelloGitHubTheme Server (127.0.0.1:8080)
cd /d "%~dp0"
echo Starting HelloGitHubTheme server on http://127.0.0.1:8080 ...
echo Close this window or press Ctrl+C to stop the server.
echo.
python server.py --host 127.0.0.1 --port 8080
pause
