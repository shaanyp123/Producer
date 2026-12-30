@echo off
setlocal
cd /d "%~dp0"
title Producer - Discord listening test

where node >nul 2>nul
if errorlevel 1 goto :nonode
cd discord

rem Install the helper's parts, but only when the list has changed.
fc /b package-lock.json "node_modules\installed.lock" >nul 2>nul
if not errorlevel 1 goto :run
echo Installing what the Discord helper needs. This takes a minute...
call npm ci --no-audit --no-fund
if errorlevel 1 goto :failed
copy /y package-lock.json "node_modules\installed.lock" >nul

:run
node listen-test.mjs
echo.
pause
exit /b 0

:nonode
echo.
echo Node.js is not installed yet.
echo Get the LTS version from https://nodejs.org and install it with the default choices.
echo Then run discord-test.bat again.
echo.
pause
exit /b 1

:failed
echo.
echo Setup did not finish. Check your internet connection and run discord-test.bat again.
echo.
pause
exit /b 1
