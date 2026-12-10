@echo off
setlocal
rem This file lives in the tools folder; go up to the project folder, where .venv and the modules are.
cd /d "%~dp0.."
rem Runs the GPU check with the regular python.org Python 3.13 (not the Microsoft Store one) and the packages of the .venv. Changes nothing.
set "GP=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%GP%" goto nopy
if not exist ".venv\Lib\site-packages" goto nov
set "PYTHONPATH=%~dp0..\.venv\Lib\site-packages"
"%GP%" tools\diag_gpu.py _pythonorg
goto done
:nopy
echo python.org Python 3.13 was not found at %GP%
goto done
:nov
echo Run run.bat once first so the .venv exists.
:done
pause
