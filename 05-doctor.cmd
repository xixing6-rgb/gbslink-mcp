@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" -X utf8 diagnose.py
set "RESULT=%ERRORLEVEL%"
if not defined GBSLINK_NO_PAUSE pause
exit /b %RESULT%
:missing
echo Run 01-setup.cmd first.
if not defined GBSLINK_NO_PAUSE pause
exit /b 1
