@echo off
title Folder Icon Maker
cd /d "%~dp0"
where pythonw >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or pythonw is not on PATH.
    echo Install Python 3.10+ from https://python.org/downloads/
    pause
    exit /b 1
)
start "" pythonw ICONS.py
exit
