@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto nov
call ".venv\Scripts\activate.bat"
python diag_gpu.py
goto done
:nov
echo Run run.bat once first so the environment is set up.
:done
pause
