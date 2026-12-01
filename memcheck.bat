@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Run run.bat once first so the environment is set up.
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
echo Gleek3Deek memory check. Opens models again and again and watches whether memory keeps growing. Example: memcheck.bat C:\models\car.glb --cycles 20
python main.py memcheck %*
echo.
echo Report: %~dp0memcheck_out
pause
