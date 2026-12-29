@echo off
setlocal
cd /d "%~dp0"
title Producer

set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% --version >nul 2>nul
if errorlevel 1 goto :nopython

if exist ".venv\Scripts\python.exe" goto :haveenv
echo First run: setting things up. This takes a minute or two...
%PY% -m venv .venv
if errorlevel 1 goto :failed

:haveenv
rem Install the parts Producer needs, but only when the list has changed,
rem so starting up later does not need the internet.
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if not errorlevel 1 goto :ready
echo Installing what Producer needs...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
copy /y requirements.txt ".venv\requirements.installed" >nul

:ready
if not exist ".env" copy ".env.example" ".env" >nul
".venv\Scripts\python.exe" -m producer
echo.
echo Producer has stopped.
pause
exit /b 0

:nopython
echo.
echo Python is not installed yet.
echo Get Python 3.12 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer. Then run start.bat again.
echo.
pause
exit /b 1

:failed
echo.
echo Setup did not finish. Check your internet connection and run start.bat again.
echo.
pause
exit /b 1
