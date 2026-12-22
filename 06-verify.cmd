@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if exist "%~dp0.venv\Scripts\python.exe" goto localpy
where py.exe >nul 2>nul
if errorlevel 1 goto systempy
py -3 -I -X utf8 "%~dp0verify_package.py" "%~1" "%~2"
goto finish
:systempy
python -I -X utf8 "%~dp0verify_package.py" "%~1" "%~2"
goto finish
:localpy
"%~dp0.venv\Scripts\python.exe" -I -X utf8 "%~dp0verify_package.py" "%~1" "%~2"
:finish
set "RESULT=%ERRORLEVEL%"
if not defined GBSLINK_NO_PAUSE pause
exit /b %RESULT%
