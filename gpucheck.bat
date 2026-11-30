@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first so the environment is set up.
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
echo Gleek3Deek GPU check. Use "gpucheck.bat --update" to save the current pictures as the references.
python main.py gpucheck %*
echo.
echo Report and pictures: %~dp0gpucheck_out
pause
