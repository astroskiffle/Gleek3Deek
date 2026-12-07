@echo off
setlocal
cd /d "%~dp0"
rem Adds the optional ray tracer (Look > Path-traced view) to Gleek3Deek's Python environment. Needs an NVIDIA graphics card.
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first, so the Gleek3Deek environment folder .venv exists.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install mitsuba
echo.
echo Done. Restart Gleek3Deek, then use Look ^> Path-traced view.
pause
