@echo off
setlocal
rem This file lives in the tools folder; go up to the project folder, where .venv and the modules are.
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" goto nov
call ".venv\Scripts\activate.bat"
python tools\diag_gpu.py
goto done
:nov
echo Run run.bat once first so the environment is set up.
:done
pause
