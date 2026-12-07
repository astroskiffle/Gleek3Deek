@echo off
setlocal
cd /d "%~dp0"
rem Probe for the path-traced sky: how does the ray tracer report what is model and what is sky? Writes diag_ptalpha_out.txt.
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first, so Gleek3Deek's environment (.venv) exists.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" diag_ptalpha.py
echo.
echo Finished. Results are in diag_ptalpha_out.txt
pause
