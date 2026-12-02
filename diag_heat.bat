@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Usage: diag_heat.bat model.glb
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first so the environment is set up.
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python diag_heat.py %*
pause
