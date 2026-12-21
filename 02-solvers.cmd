@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" -X utf8 bootstrap.py solvers
goto finish
:missing
echo Run 01-setup.cmd first.
exit /b 1

:finish
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo GBSLink failed. Please check the messages above.
if not defined GBSLINK_NO_PAUSE pause
exit /b %RESULT%
