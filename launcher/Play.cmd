@echo off
setlocal
chcp 65001 >nul
title Skyrim LE + Sentient RU
cd /d "%~dp0" || exit /b 1
python.exe -I -B -u -X utf8 "%~dp0start.py"
if errorlevel 1 pause
