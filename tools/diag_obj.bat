@echo off
setlocal
rem This file lives in the tools folder; go up to the project folder, where .venv and the modules are.
cd /d "%~dp0.."
if "%~1"=="" (
    echo Usage: diag_obj.bat model.obj model.glb
    pause
    exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first so the environment is set up.
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python tools\diag_obj.py %*
pause
