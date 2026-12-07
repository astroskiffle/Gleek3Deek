@echo off
setlocal
cd /d "%~dp0"
rem Rebuilds the .venv on the regular python.org Python 3.13, with the same packages. The old one is kept as .venv_store.
set "GP=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%GP%" goto nopy
if not exist ".venv\Scripts\python.exe" goto noold
if exist ".venv_store" goto already
".venv\Scripts\python.exe" -m pip freeze > "%TEMP%\gleek_freeze.txt"
ren ".venv" ".venv_store"
"%GP%" -m venv ".venv"
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r "%TEMP%\gleek_freeze.txt"
if errorlevel 1 goto fail
echo ok> ".venv\.gleek_installed"
echo ok> ".venv\.gleek_xatlas"
echo.
echo Done. Start Gleek3Deek with run.bat. The old environment is in .venv_store ^(delete it when you are happy^).
goto done
:nopy
echo python.org Python 3.13 was not found at %GP%
goto done
:noold
echo There is no .venv here yet. Run run.bat once first.
goto done
:already
echo .venv_store already exists: rename or delete it first, so nothing is overwritten.
goto done
:fail
echo Something failed. To go back: delete .venv, then rename .venv_store to .venv.
:done
pause
