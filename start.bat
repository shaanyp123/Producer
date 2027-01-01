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
rem Parts that are already installed and known to work stay at exactly the version
rem they are (the list is written by Producer after it has run properly), so an
rem update adds what is new without swapping working parts for brand-new builds.
set "PIN="
if exist ".venv\known-good.txt" set "PIN=-c .venv\known-good.txt"
fc /b requirements.txt ".venv\requirements.installed" >nul 2>nul
if not errorlevel 1 goto :ready
echo Installing what Producer needs...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt %PIN%
if not errorlevel 1 goto :reqdone
if not defined PIN goto :failed
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
:reqdone
copy /y requirements.txt ".venv\requirements.installed" >nul

:ready
rem Voice parts (microphone, hotkeys, speech-to-text). If these fail to
rem install, Producer still starts and the typed box still works.
fc /b requirements-voice.txt ".venv\voice.installed" >nul 2>nul
if not errorlevel 1 goto :run
echo Installing the voice parts. This one can take a few minutes...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements-voice.txt %PIN%
if not errorlevel 1 goto :voicedone
if not defined PIN goto :novoice
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements-voice.txt
if errorlevel 1 goto :novoice
:voicedone
copy /y requirements-voice.txt ".venv\voice.installed" >nul
goto :run

:novoice
echo.
echo The voice parts did not install, so push-to-talk is off for now.
echo Everything else works. Run start.bat again later to retry.
echo.

:run
rem The Discord helper's parts. Only if Node.js is installed, and only when the list has changed.
rem If this fails, everything except the Discord features still works.
where node >nul 2>nul
if errorlevel 1 goto :launch
fc /b "discord\package-lock.json" "discord\node_modules\installed.lock" >nul 2>nul
if not errorlevel 1 goto :launch
echo Installing the Discord helper's parts. This takes a minute...
pushd discord
call npm ci --no-audit --no-fund >nul 2>nul
if not errorlevel 1 copy /y package-lock.json "node_modules\installed.lock" >nul
popd

:launch
if not exist ".env" copy ".env.example" ".env" >nul
rem Everything in the brackets below is read in one go before Producer starts,
rem so an update can safely replace this file while it is running.
rem Exit code 42 means "I just updated myself, start me again".
rem If Producer stops with an error while a fresh update has not yet been seen
rem working, the update is undone and the previous version is started instead.
(
  ".venv\Scripts\python.exe" -m producer
  if errorlevel 42 if not errorlevel 43 (
    set "PRODUCER_OPEN_PANEL=0"
    call "%~f0"
    exit /b 0
  )
  if errorlevel 1 if exist "data\update\pending" if exist "rollback.py" (
    echo.
    echo The update did not start properly. Putting the previous version back...
    ".venv\Scripts\python.exe" rollback.py
    set "PRODUCER_OPEN_PANEL=0"
    call "%~f0"
    exit /b 0
  )
  echo.
  echo Producer has stopped.
  pause
  exit /b 0
)

:nopython
echo.
echo Python is not installed yet.
echo Get Python 3.12 from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer. Then run start.bat again.
echo.
pause
exit /b 1

:failed
rem If this happened right after an update, undo the update and start the previous version.
if exist "data\update\pending" if exist "rollback.py" if exist ".venv\Scripts\python.exe" (
  echo.
  echo The new version needs parts that would not install. Putting the previous version back...
  ".venv\Scripts\python.exe" rollback.py "the new version's parts would not install"
  call "%~f0"
  exit /b 0
)
echo.
echo Setup did not finish. Check your internet connection and run start.bat again.
echo.
pause
exit /b 1
