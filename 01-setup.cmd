@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
chcp 65001 >nul
where py.exe >nul 2>nul
if errorlevel 1 goto usepython
py -3 -X utf8 bootstrap.py setup %*
goto finish
:usepython
python -X utf8 bootstrap.py setup %*

:finish
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" echo GBSLink failed. Please check the messages above.
if not defined GBSLINK_NO_PAUSE pause
exit /b %RESULT%
