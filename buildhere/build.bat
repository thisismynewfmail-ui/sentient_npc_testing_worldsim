@echo off
rem ===========================================================================
rem  Sentient World: Rust & Bloom - Windows build
rem
rem  Builds buildhere\SentientWorldSim.exe as a single-file program with
rem  PyInstaller, using a private virtual environment (buildhere\.venv) so
rem  nothing is installed into your system Python.
rem
rem  Needs Python 3.10 or newer from https://www.python.org/downloads/
rem  (tick "Add python.exe to PATH" in the installer). Just double-click.
rem ===========================================================================
setlocal enableextensions
title Sentient World - build
cd /d "%~dp0.."
set "ROOT=%CD%"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo Python was not found. Install Python 3.10+ from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during installation, then run this again.
    goto :fail
)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo Python 3.10 or newer is required.
    %PY% --version
    goto :fail
)

if not exist "%ROOT%\buildhere\.venv\Scripts\python.exe" (
    echo Creating a private build environment in buildhere\.venv ...
    %PY% -m venv "%ROOT%\buildhere\.venv"
    if errorlevel 1 goto :fail
)
set "VPY=%ROOT%\buildhere\.venv\Scripts\python.exe"

echo Installing PyInstaller ...
"%VPY%" -m pip install --disable-pip-version-check --upgrade pip pyinstaller
if errorlevel 1 goto :fail

echo Checking the game code ...
"%VPY%" -c "import sys; sys.path.insert(0, r'%ROOT%'); import sentient.app, sentient.sim.session, sentient.sim.npcs; print('ok')"
if errorlevel 1 goto :fail

echo Building SentientWorldSim.exe (this takes a minute) ...
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --console ^
    --name SentientWorldSim ^
    --icon "%ROOT%\buildhere\icon.ico" ^
    --add-data "%ROOT%\web;web" ^
    --collect-submodules sentient ^
    --paths "%ROOT%" ^
    --distpath "%ROOT%\buildhere\dist" ^
    --workpath "%ROOT%\buildhere\build" ^
    --specpath "%ROOT%\buildhere\build" ^
    "%ROOT%\main.py"
if errorlevel 1 goto :fail

copy /y "%ROOT%\buildhere\dist\SentientWorldSim.exe" "%ROOT%\buildhere\SentientWorldSim.exe" >nul
if errorlevel 1 goto :fail

echo.
echo Done: %ROOT%\buildhere\SentientWorldSim.exe
echo Double-click it to play. Saves go to buildhere\SentientWorldData.
echo.
pause
exit /b 0

:fail
echo.
echo The build did not finish. Scroll up for the reason.
pause
exit /b 1
