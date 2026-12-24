@echo off
title Road to Pro Trader - AI Trading Desk
cd /d "%~dp0"
echo Starting Road to Pro Trader Cockpit at http://127.0.0.1:8055 ...
start "" http://127.0.0.1:8055
".venv\Scripts\python.exe" server.py
pause
